# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Software volume must scale samples the same way on every interpreter.

Pyodide imports the `micropython` shim, where ``viper`` does nothing, and
Python 3.14 compiles viper source without complaint. Volume then ran a plain
Python loop that read bytes as 16-bit samples.
"""

from pathlib import Path
import sys
import unittest
from unittest import mock

_TESTS = Path(__file__).resolve().parent
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))
import _env  # noqa: E402, F401

import audiodev  # noqa: E402
from audiodev import AudioFormat  # noqa: E402


class ScalePCMTests(unittest.TestCase):
    def test_85_percent_of_signed_16_bit_samples(self):
        fmt = AudioFormat(16000, 1, 16)
        samples = [0, 1000, -1000, 32767, -32768, 12345, -12345, 7]
        source = b"".join(s.to_bytes(2, "little", signed=True) for s in samples)
        target = bytearray(len(source))
        self.assertEqual(len(source), audiodev._scale_pcm(source, target, fmt, 85))
        for i, s in enumerate(samples):
            got = int.from_bytes(target[2 * i : 2 * i + 2], "little", signed=True)
            self.assertAlmostEqual(s * 0.85, got, delta=1.5, msg="sample %d" % i)

    def test_only_a_micropython_interpreter_gets_the_viper_loop(self):
        # The shim is importable here, so a compile that succeeds is no proof.
        import micropython  # noqa: F401

        if sys.implementation.name != "micropython":
            self.assertIsNone(audiodev._scale16)
        with mock.patch.object(sys, "implementation", mock.Mock(name="impl")) as impl:
            impl.name = "cpython"
            self.assertIsNone(audiodev._install_scale16())


class BrowserCushionTests(unittest.TestCase):
    def test_pyodide_gets_six_chunks_at_low_latency(self):
        from audiodev import auto

        seen = {}

        def fake_audio_out(pcm, **kwargs):
            seen.update(kwargs)

        with (
            mock.patch.object(auto, "pcm_out", return_value=object()),
            mock.patch("audiodev.sample_out.AudioOut", fake_audio_out),
            mock.patch.object(auto, "host_kind", return_value="desktop"),
            mock.patch.object(sys, "platform", "emscripten"),
        ):
            auto.audio_out(latency="low")
        self.assertEqual(6, seen["lookahead_chunks"])
        self.assertEqual(10, seen["chunk_ms"])


if __name__ == "__main__":
    unittest.main()
