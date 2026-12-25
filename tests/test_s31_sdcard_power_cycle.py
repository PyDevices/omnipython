# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""The ESP32-S31-Touch-LCD-4.3C power-cycles its microSD card once per session."""

import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest import mock

_TESTS = Path(__file__).resolve().parent
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))
import _env  # noqa: E402

_PATH = _env.ROOT / "board_configs" / "fbdisplay" / "esp32-s31-touch-lcd-4_3c" / "board_peripherals.py"


class SdcardPowerCycleTests(unittest.TestCase):
    def setUp(self):
        self.log = []
        log = self.log

        class Pin:
            OUT, IN = "out", "in"

            def __init__(self, num, mode=None, pull=-1, value=None):
                log.append(("pin", num, mode, value))

        machine = types.ModuleType("machine")
        machine.Pin = Pin
        machine.SDCard = lambda **kw: log.append(("card",)) or object()
        sleep = mock.patch("time.sleep_ms", lambda ms: log.append(("sleep", ms)), create=True)
        sleep.start()
        self.addCleanup(sleep.stop)
        spec = importlib.util.spec_from_file_location("s31_peripherals", _PATH)
        self.mod = importlib.util.module_from_spec(spec)
        patches = mock.patch.dict(sys.modules, {"machine": machine, "boarddev": mock.MagicMock()})
        patches.start()
        self.addCleanup(patches.stop)
        try:
            spec.loader.exec_module(self.mod)
        except ImportError as e:
            self.skipTest("board config needs a module this host lacks: %s" % e)

    def test_first_call_cycles_power_with_bus_released(self):
        self.mod.sdcard()
        i = self.log.index(("card",))
        before = self.log[:i]
        self.assertEqual(before[0], ("pin", 56, "out", 1))
        self.assertEqual([e[1] for e in before[1:7]], [20, 21, 22, 23, 24, 25])
        self.assertTrue(all(e[2] == "in" for e in before[1:7]))
        self.assertIn(("sleep", 50), before)
        self.assertIn(("pin", 56, "out", 0), before)
        self.assertEqual(before[-1], ("pin", 56, "out", 0))

    def test_later_calls_leave_the_card_powered(self):
        self.mod.sdcard()
        del self.log[:]
        self.mod.sdcard()
        self.assertNotIn(("pin", 56, "out", 1), self.log)


if __name__ == "__main__":
    unittest.main()
