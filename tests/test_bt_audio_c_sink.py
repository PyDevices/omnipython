# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Check that a Bluetooth speaker's output hands the audio pump the source's C sink."""

from pathlib import Path
import sys
import types
import unittest
from unittest import mock

_TESTS = Path(__file__).resolve().parent
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))
import _env  # noqa: E402, F401

_ENDPOINTKIT = str(_TESTS.parent / "packages" / "endpointkit")
if _ENDPOINTKIT not in sys.path:
    sys.path.insert(0, _ENDPOINTKIT)

sys.modules.setdefault("btclassic", types.ModuleType("btclassic"))

from audiodev import AudioFormat  # noqa: E402
from audiodev import pump  # noqa: E402
from audiodev.bt_audio import SourceOutput  # noqa: E402


class _Source:
    """A source on firmware without a C sink."""

    def __init__(self):
        self.rate = 0
        self.channels = 0
        self.status = "stopped"
        self.streaming = True
        self.gain = 100

    def write(self, buf):
        return len(buf)

    def stats(self):
        return {"writable": 6750}


class _SinkSource(_Source):
    """A source whose firmware publishes a C sink."""

    def c_sink(self):
        return b"PCMS-blob"


FMT = AudioFormat(44100, 2, 16)


class CSink(unittest.TestCase):
    def test_no_c_sink_without_firmware_support(self):
        self.assertFalse(hasattr(SourceOutput(_Source(), FMT), "c_sink"))

    def test_c_sink_sets_the_source_up_and_hands_its_blob(self):
        src = _SinkSource()
        out = SourceOutput(src, FMT)
        out.set_volume(30)
        self.assertEqual(out.c_sink(), b"PCMS-blob")
        self.assertEqual((src.rate, src.channels, src.status, src.gain), (44100, 2, "playing", 30))
        self.assertTrue(out.is_open)
        out.set_volume(70)
        self.assertEqual(src.gain, 70)

    def test_capacity_is_the_writable_room_in_bytes(self):
        out = SourceOutput(_SinkSource(), FMT)
        self.assertEqual(out.capacity(), 6750 * 4)

    def test_pump_leaves_hardware_volume_to_the_output(self):
        out = SourceOutput(_SinkSource(), FMT)
        out.set_volume(30)
        self.assertEqual(pump.SinkDriver(out)._gain(), 1.0)

    def test_pump_scales_a_software_volume_output(self):
        class _Plain(_SinkSource):
            def __init__(self):
                super().__init__()
                del self.gain

        out = SourceOutput(_Plain(), FMT)
        out.set_volume(30)
        self.assertAlmostEqual(pump.SinkDriver(out)._gain(), 0.3)

    def test_pump_runs_low_with_its_stack_in_psram(self):
        spawned = {}

        class _Pump:
            def spawn(self, *args, **kwargs):
                spawned.update(kwargs)

        sample = types.SimpleNamespace(sample_rate=44100, channel_count=2, bits_per_sample=16)
        driver = pump.SinkDriver(SourceOutput(_SinkSource(), FMT))
        with mock.patch.object(pump, "module", lambda: _Pump()), \
                mock.patch.object(pump, "block_size", lambda s: 4096):
            driver.spawn(sample, bytearray(64))
        self.assertEqual((spawned["prio"], spawned["psram"]), (6, True))
        self.assertEqual(spawned["sink"], b"PCMS-blob")
        # The source is kept as full as it allows: a block whenever one fits.
        self.assertEqual(spawned["sink_room"], 4096)


if __name__ == "__main__":
    unittest.main()
