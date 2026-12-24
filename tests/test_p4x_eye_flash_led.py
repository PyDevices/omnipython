# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""The ESP32-P4X-EYE's flash LED stays off until a program asks for it.

GPIO 23 is the white flash LED beside the lens. Declared as the board's
``STATUS_LIGHT`` it lit at every boot, so the board declares no status light
and ``led()`` is the only thing that drives the pin.
"""

from pathlib import Path
import sys
import unittest
from unittest import mock

_TESTS = Path(__file__).resolve().parent
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))
from test_board_sleep_disarm import Pin, load  # noqa: E402

FLASH = 23


class FlashLedTests(unittest.TestCase):
    def test_importing_the_board_leaves_the_flash_alone(self):
        module, _chip, _machine = load("esp32-p4x-eye")
        self.assertFalse(hasattr(module, "STATUS_LIGHT"))
        self.assertNotIn(FLASH, Pin.state)

    def test_led_hands_out_the_flash_switched_off(self):
        module, _chip, machine = load("esp32-p4x-eye")
        self.assertIn("led", module.PERIPHERALS)
        with mock.patch.dict(sys.modules, machine=machine):
            led = module.led()
        self.assertEqual(led.num, FLASH)
        self.assertEqual(Pin.state[FLASH]["value"], 0)


if __name__ == "__main__":
    unittest.main()
