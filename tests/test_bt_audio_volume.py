# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Check that a Bluetooth speaker's volume is the source's gain, not a per-sample loop."""

from pathlib import Path
import struct
import sys
import types
import unittest

_TESTS = Path(__file__).resolve().parent
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))
import _env  # noqa: E402, F401

_ENDPOINTKIT = str(_TESTS.parent / "packages" / "endpointkit")
if _ENDPOINTKIT not in sys.path:
    sys.path.insert(0, _ENDPOINTKIT)

sys.modules.setdefault("btclassic", types.ModuleType("btclassic"))

from audiodev import AudioFormat  # noqa: E402
from audiodev.bt_audio import SourceOutput  # noqa: E402


class _Source:
    """Takes everything written, like a source whose stream has room."""

    def __init__(self):
        self.rate = 44100
        self.channels = 2
        self.status = "stopped"
        self.streaming = True
        self.written = []

    def write(self, buf):
        self.written.append(bytes(buf))
        return len(buf)

    def stats(self):
        return {}


class _GainSource(_Source):
    def __init__(self):
        super().__init__()
        self.gain = 100


FMT = AudioFormat(44100, 2, 16)
PCM = struct.pack("<4h", 10000, -10000, 20000, -20000)


class SourceGain(unittest.TestCase):
    def test_volume_sets_gain_and_leaves_samples(self):
        src = _GainSource()
        out = SourceOutput(src, FMT)
        out.set_volume(40)
        out.write(PCM)
        self.assertEqual(src.gain, 40)
        self.assertEqual(src.written, [PCM])

    def test_mute_and_unmute(self):
        src = _GainSource()
        out = SourceOutput(src, FMT)
        out.set_volume(70)
        out.open()
        out.mute(True)
        self.assertEqual(src.gain, 0)
        out.set_volume(50)
        self.assertEqual(src.gain, 0)
        out.mute(False)
        self.assertEqual(src.gain, 50)

    def test_open_applies_volume_set_before(self):
        src = _GainSource()
        out = SourceOutput(src, FMT)
        out.set_volume(25)
        src.gain = 100
        out.open()
        self.assertEqual(src.gain, 25)

    def test_source_without_gain_scales_samples(self):
        src = _Source()
        out = SourceOutput(src, FMT)
        out.set_volume(50)
        out.write(PCM)
        self.assertEqual(src.written, [struct.pack("<4h", 5000, -5000, 10000, -10000)])


if __name__ == "__main__":
    unittest.main()
