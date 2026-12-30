# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""A P4 board's ``sdcard()`` says when the SD slot is held, and frees nothing.

On the board a second ``SDCard`` while an earlier one holds the slot fails with
ESP_ERR_INVALID_ARG (-258). The earlier card may be mounted, or shared with a
computer as a USB drive, so ``sdcard()`` must not deinit it: it raises an
OSError that names the cause. These load each P4 board_peripherals.py with a
stand-in ``machine``.
"""

import errno
import importlib.util
from pathlib import Path
import sys
import time
import types
import unittest
from unittest import mock

_TESTS = Path(__file__).resolve().parent
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))
import _env  # noqa: E402

_EYE_PATH = "board_configs/busdisplay/spi/esp32-p4x-eye"
_PATHS = (
    "board_configs/fbdisplay/esp32-p4-wifi6-dev-kit_kedei-5in-dsi",
    "board_configs/fbdisplay/esp32-p4-wifi6-dev-kit_lt8912b-hdmi",
    "board_configs/fbdisplay/esp32-p4-wifi6-dev-kit_pi-7in-dsi",
    "board_configs/fbdisplay/esp32-p4-eth_lcdwiki-5in-dsi",
    "board_configs/nodisplay/esp32-p4-wifi6-dev-kit",
    "board_configs/nodisplay/esp32-p4-eth",
    "board_configs/busdisplay/spi/esp32-p4-wifi6_pico-lcd-1.8_pico-audio",
    "board_configs/busdisplay/spi/esp32-p4-wifi6_pico-restouch-lcd-3.5",
    _EYE_PATH,
    "board_configs/fbdisplay/esp32-p4-wifi6-touch-lcd-4b",
    "board_configs/fbdisplay/esp32-p4-wifi6_lt8912b-hdmi",
)


class Slot:
    """The SD slot: one card at a time, like the SD host driver."""

    def __init__(self, card_present=True):
        self.holder = None
        self.card_present = card_present
        self.deinits = 0
        slot = self

        class SDCard:
            def __init__(self, **kwargs):
                if slot.holder is not None:
                    raise OSError(-258, "ESP_ERR_INVALID_ARG")
                if not slot.card_present:
                    raise OSError(263, "ESP_ERR_TIMEOUT")
                slot.holder = self

            def deinit(self):
                slot.deinits += 1
                slot.holder = None

        self.SDCard = SDCard

    def modules(self):
        machine = types.ModuleType("machine")
        machine.SDCard = self.SDCard
        machine.Pin = lambda *a, **k: types.SimpleNamespace(value=lambda v=None: 0)
        machine.Pin.OUT = machine.Pin.IN = 0
        return {"machine": machine}


def _load(path, modules):
    spec = importlib.util.spec_from_file_location("p4_peripherals_under_test", _env.ROOT / path / "board_peripherals.py")
    module = importlib.util.module_from_spec(spec)
    with mock.patch.dict(sys.modules, modules):
        spec.loader.exec_module(module)
    return module


class P4SdcardTests(unittest.TestCase):
    def each(self, card_present=True):
        for path in _PATHS:
            with self.subTest(path=path):
                slot = Slot(card_present)
                modules = slot.modules()
                bp = _load(path, modules)
                with mock.patch.dict(sys.modules, modules), mock.patch.object(time, "sleep_ms", lambda ms: None, create=True):
                    yield bp, slot

    def test_a_held_slot_says_so_and_frees_nothing(self):
        for bp, slot in self.each():
            first = bp.sdcard()  # mounted and unmounted, never deinit'd
            with self.assertRaises(OSError) as raised:
                bp.sdcard()
            self.assertEqual(raised.exception.args[0], errno.EBUSY)
            self.assertIn("deinit()", str(raised.exception.args[1]))
            self.assertEqual(slot.deinits, 0)
            self.assertIs(slot.holder, first)

    def test_a_card_shared_with_a_computer_is_left_alone(self):
        for bp, slot in self.each():
            shared = bp.sdcard()  # what usbdev's _share_card keeps as its bdev
            for _ in range(2):
                with self.assertRaises(OSError):
                    bp.sdcard()
            self.assertEqual(slot.deinits, 0)
            self.assertIs(slot.holder, shared)

    def test_a_card_deinitted_by_its_user_is_replaced(self):
        for bp, slot in self.each():
            bp.sdcard().deinit()
            self.assertIsNotNone(bp.sdcard())

    def test_devkit_configs_pass_sd_electrical_settings(self):
        for path in _PATHS:
            if "esp32-p4-wifi6-dev-kit" not in path:
                continue
            for supports_options in (True, False):
                with self.subTest(path=path, supports_options=supports_options):
                    slot = Slot()
                    modules = slot.modules()
                    calls = []

                    def sdcard(**kwargs):
                        calls.append(kwargs)
                        if not supports_options and "drive_strength" in kwargs:
                            raise TypeError("unexpected keyword argument")
                        return slot.SDCard(**kwargs)

                    modules["machine"].SDCard = sdcard
                    bp = _load(path, modules)
                    with mock.patch.dict(sys.modules, modules):
                        self.assertIs(bp.sdcard(), slot.holder)
                    self.assertEqual(calls[0].get("drive_strength"), 1)
                    self.assertEqual(calls[0].get("power_pin"), 45)
                    self.assertEqual(calls[0]["width"], 4)
                    self.assertEqual(len(calls), 1 if supports_options else 2)
                    if not supports_options:
                        self.assertNotIn("drive_strength", calls[1])
                        self.assertNotIn("power_pin", calls[1])

    def test_a_missing_card_gives_its_own_error(self):
        for bp, slot in self.each(card_present=False):
            with self.assertRaises(OSError) as raised:
                bp.sdcard()
            self.assertNotEqual(raised.exception.args[0], errno.EBUSY)
            self.assertEqual(raised.exception.args[0], 263)

    def test_eye_passes_sd_electrical_settings_and_retries_legacy_constructor(self):
        card = object()
        base = {"slot": 0, "width": 4, "freq": 40_000_000}
        modern = dict(base, drive_strength=2, power_pin=46)

        def legacy_sdcard(*, slot, width, freq):
            return card

        for supports_options in (True, False):
            with self.subTest(supports_options=supports_options):
                modules = Slot().modules()
                constructor = mock.Mock(return_value=card, side_effect=None if supports_options else legacy_sdcard)
                modules["machine"].SDCard = constructor
                bp = _load(_EYE_PATH, modules)
                with mock.patch.dict(sys.modules, modules), mock.patch.object(time, "sleep_ms", lambda ms: None, create=True):
                    self.assertIs(bp.sdcard(), card)
                expected = [mock.call(**modern)]
                if not supports_options:
                    expected.append(mock.call(**base))
                self.assertEqual(constructor.call_args_list, expected)


if __name__ == "__main__":
    unittest.main()
