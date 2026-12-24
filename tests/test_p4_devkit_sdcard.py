# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""The P4 dev kit's SD slot takes one ``machine.SDCard`` at a time.

On the board a second ``SDCard(slot=0)`` while an earlier one still holds the
slot fails with ESP_ERR_INVALID_ARG (-258), even though the card is fine. An
earlier card that was mounted and unmounted but never deinit'd is enough, so
``sdcard()`` frees the one it handed out before it makes the next. These load
each dev-kit board_peripherals.py with a stand-in ``machine``.
"""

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

_PATHS = (
    "board_configs/fbdisplay/esp32-p4-wifi6-dev-kit_kedei-5in-dsi/board_peripherals.py",
    "board_configs/fbdisplay/esp32-p4-wifi6-dev-kit_lt8912b-hdmi/board_peripherals.py",
    "board_configs/fbdisplay/esp32-p4-wifi6-dev-kit_pi-7in-dsi/board_peripherals.py",
    "board_configs/nodisplay/esp32-p4-wifi6-dev-kit/board_peripherals.py",
)


def _machine(slot_users, empty=False):
    machine = types.ModuleType("machine")

    class SDCard:
        def __init__(self, **kwargs):
            if empty:
                raise OSError(-259, "ESP_ERR_INVALID_STATE")
            if slot_users:
                raise OSError(-258, "ESP_ERR_INVALID_ARG")
            slot_users.append(self)
            self.kwargs = kwargs

        def deinit(self):
            if self in slot_users:
                slot_users.remove(self)

    machine.SDCard = SDCard
    return machine


def _load(path, machine):
    spec = importlib.util.spec_from_file_location("p4_devkit_peripherals_under_test", _env.ROOT / path)
    module = importlib.util.module_from_spec(spec)
    with mock.patch.dict(sys.modules, {"machine": machine}):
        spec.loader.exec_module(module)
    return module


class DevKitSdcardTests(unittest.TestCase):
    def each(self):
        for path in _PATHS:
            with self.subTest(path=path):
                users = []
                machine = _machine(users)
                yield _load(path, machine), machine, users

    def test_card_let_go_without_deinit_does_not_block_the_next(self):
        for bp, machine, users in self.each():
            with mock.patch.dict(sys.modules, {"machine": machine}):
                first = bp.sdcard()
                second = bp.sdcard()  # first was mounted, unmounted, never deinit'd
            self.assertIsNot(first, second)
            self.assertEqual(users, [second])

    def test_card_deinitted_by_its_user_is_fine(self):
        for bp, machine, users in self.each():
            with mock.patch.dict(sys.modules, {"machine": machine}):
                bp.sdcard().deinit()
                card = bp.sdcard()
            self.assertEqual(users, [card])

    def test_pins_and_width_pass_through(self):
        for bp, machine, users in self.each():
            with mock.patch.dict(sys.modules, {"machine": machine}):
                card = bp.sdcard(width=1)
            self.assertEqual(card.kwargs, dict(slot=0, width=1, sck=43, cmd=44, data=(39,)))

    def test_a_missing_card_still_raises(self):
        for path in _PATHS:
            with self.subTest(path=path):
                machine = _machine([], empty=True)
                bp = _load(path, machine)
                with mock.patch.dict(sys.modules, {"machine": machine}):
                    with self.assertRaises(OSError):
                        bp.sdcard()


if __name__ == "__main__":
    unittest.main()
