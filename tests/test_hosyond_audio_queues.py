# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""The Hosyond 2.8" config sizes its speaker buffers from the latency asked for."""

import importlib.util
from pathlib import Path
import sys
import unittest

_TESTS = Path(__file__).resolve().parent
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))
import _env  # noqa: E402, F401

_PATH = (
    _TESTS.parent
    / "board_configs/busdisplay/spi/hosyond_esp32s3_2_8_ili9341_ft6336/board_peripherals.py"
)
_spec = importlib.util.spec_from_file_location("hosyond_board_peripherals", _PATH)
bp = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = bp
_spec.loader.exec_module(bp)


class OutQueueTests(unittest.TestCase):
    wire = bp.AUDIO_OUT.default

    def test_low_latency_buffers_less_than_the_default(self):
        default_ibuf, default_pace = bp._out_queues(self.wire, None, None)
        low_ibuf, low_pace = bp._out_queues(self.wire, "low", None)
        self.assertLess(low_ibuf, default_ibuf)
        self.assertLess(low_pace, default_pace)

    def test_the_pacing_queue_fits_inside_the_i2s_buffer(self):
        frame = self.wire.rate * self.wire.frame_size // 1000
        for latency in (None, "buffered", "low"):
            ibuf, pace = bp._out_queues(self.wire, latency, None)
            self.assertLessEqual(pace * frame, ibuf)

    def test_default_holds_a_100_ms_chunk(self):
        ibuf, pace = bp._out_queues(self.wire, None, None)
        self.assertGreaterEqual(pace * self.wire.rate * self.wire.frame_size // 1000, 100 * 48)

    def test_queue_ms_is_honoured(self):
        ibuf, pace = bp._out_queues(self.wire, None, 60)
        self.assertEqual(pace, 60)


if __name__ == "__main__":
    unittest.main()
