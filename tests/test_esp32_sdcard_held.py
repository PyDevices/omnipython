# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""An ESP32 board's ``sdcard()`` says when the SD slot is held, and frees nothing.

Same contract as the P4 boards (``test_p4_devkit_sdcard``): a second
``SDCard`` while an earlier one holds the slot fails inside the driver, and
``sdcard()`` turns that into an OSError(EBUSY) that names the cause. It doesn't
deinit the earlier card, which may be mounted or shared with a computer. These
load each board_peripherals.py with a stand-in ``machine``.
"""

import errno
from pathlib import Path
import sys
import unittest
from unittest import mock

_TESTS = Path(__file__).resolve().parent
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))
import test_p4_devkit_sdcard as p4  # noqa: E402

# Each config and the code the driver gives for a held slot on that board.
_CONFIGS = {
    "board_configs/fbdisplay/esp32-s31-touch-lcd-4_3c": -259,
    "board_configs/busdisplay/i80/t-hmi": -259,
    "board_configs/busdisplay/spi/ili9341_esp32_audio_kit": -259,
    "board_configs/busdisplay/spi/t-embed": -259,
    "board_configs/nodisplay/esp32_audio_kit": -259,
}


class Slot(p4.Slot):
    def __init__(self, held_code, card_present=True):
        super().__init__(card_present)
        self.held_code = held_code
        slot = self
        base = self.SDCard

        class SDCard(base):
            def __init__(self, **kwargs):
                if slot.holder is not None:
                    raise OSError(slot.held_code, "held")
                super().__init__(**kwargs)

        self.SDCard = SDCard


class EspSdcardTests(unittest.TestCase):
    def each(self, card_present=True):
        for path, code in _CONFIGS.items():
            with self.subTest(path=path):
                slot = Slot(code, card_present)
                modules = slot.modules()
                bp = p4._load(path, modules)
                with mock.patch.dict(sys.modules, modules):
                    yield bp, slot

    def test_a_held_slot_says_so_and_frees_nothing(self):
        for bp, slot in self.each():
            first = bp.sdcard()
            with self.assertRaises(OSError) as raised:
                bp.sdcard()
            self.assertEqual(raised.exception.args[0], errno.EBUSY)
            self.assertIn("deinit()", str(raised.exception.args[1]))
            # MicroPython keeps the original in args[2]; CPython calls it filename.
            self.assertEqual(raised.exception.filename.args[0], slot.held_code)
            self.assertEqual(slot.deinits, 0)
            self.assertIs(slot.holder, first)

    def test_a_card_deinitted_by_its_user_is_replaced(self):
        for bp, slot in self.each():
            bp.sdcard().deinit()
            self.assertIsNotNone(bp.sdcard())

    def test_another_driver_error_is_not_mapped(self):
        for bp, slot in self.each(card_present=False):
            with self.assertRaises(OSError) as raised:
                bp.sdcard()
            self.assertEqual(raised.exception.args[0], 263)


if __name__ == "__main__":
    unittest.main()
