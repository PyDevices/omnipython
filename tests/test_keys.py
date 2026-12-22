# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Tests for the ``keycodes`` module and displaydev DOM key helpers."""

import unittest

import _env  # noqa: F401

from displaydev._domkeys import key_to_keycode
import keycodes


class TestKeyTables(unittest.TestCase):
    def test_keyname_known(self):
        self.assertEqual(keycodes.keyname(keycodes.K_a), "A")
        self.assertEqual(keycodes.keyname(keycodes.K_RETURN), "Return")
        self.assertEqual(keycodes.keyname(keycodes.K_F1), "F1")

    def test_keyname_unknown_falls_back(self):
        self.assertEqual(keycodes.keyname(0x7FFFFFFF), "Unknown")

    def test_key_lookup_by_name(self):
        self.assertEqual(keycodes.key("A"), keycodes.K_a)
        self.assertEqual(keycodes.key("Return"), keycodes.K_RETURN)

    def test_keyname_key_roundtrip(self):
        self.assertEqual(keycodes.key(keycodes.keyname(keycodes.K_z)), keycodes.K_z)

    def test_modname_known(self):
        self.assertEqual(keycodes.modname(keycodes.KMOD_NONE), "None")
        self.assertEqual(keycodes.modname(keycodes.KMOD_LSHIFT), "Left Shift")

    def test_mod_lookup_by_name(self):
        self.assertEqual(keycodes.mod("Left Shift"), keycodes.KMOD_LSHIFT)

    def test_combined_modifiers(self):
        self.assertEqual(keycodes.KMOD_CTRL, keycodes.KMOD_LCTRL | keycodes.KMOD_RCTRL)
        self.assertEqual(keycodes.KMOD_SHIFT, keycodes.KMOD_LSHIFT | keycodes.KMOD_RSHIFT)

    def test_constants_are_ints(self):
        for name in ("K_a", "K_SPACE", "K_F12", "KMOD_LALT"):
            self.assertIsInstance(getattr(keycodes, name), int)


class TestChordName(unittest.TestCase):
    def test_the_calculators_shortcuts(self):
        for key, mod, want in (
            (keycodes.K_m, keycodes.KMOD_LCTRL, "ctrl+m"),
            (keycodes.K_h, keycodes.KMOD_RCTRL, "ctrl+h"),
            (keycodes.K_F9, 0, "f9"),
            (keycodes.K_ESCAPE, 0, "escape"),
            (keycodes.K_DELETE, 0, "delete"),
            (keycodes.K_BACKSPACE, 0, "backspace"),
            (keycodes.K_RETURN, 0, "enter"),
            (keycodes.K_KP_ENTER, 0, "enter"),
        ):
            self.assertEqual(keycodes.chord_name(key, mod), want)

    def test_modifiers_come_in_one_order(self):
        both = keycodes.KMOD_LSHIFT | keycodes.KMOD_LALT | keycodes.KMOD_LCTRL
        self.assertEqual(keycodes.chord_name(keycodes.K_z, both), "ctrl+shift+alt+z")

    def test_a_letter_is_lowercase_whatever_shift_or_caps_say(self):
        self.assertEqual(keycodes.chord_name(ord("M"), keycodes.KMOD_CAPS), "m")

    def test_keypad_keys_are_the_characters_they_type(self):
        self.assertEqual(keycodes.chord_name(keycodes.K_KP_7), "7")
        self.assertEqual(keycodes.chord_name(keycodes.K_KP_0), "0")
        self.assertEqual(keycodes.chord_name(keycodes.K_KP_PLUS), "+")
        self.assertEqual(keycodes.chord_name(keycodes.K_F12), "f12")

    def test_a_modifier_on_its_own_has_no_name(self):
        self.assertIsNone(keycodes.chord_name(keycodes.K_LCTRL, keycodes.KMOD_LCTRL))
        self.assertIsNone(keycodes.chord_name(0x7FFFFFFF))


class TestDomNamedKeys(unittest.TestCase):
    def test_arrows_and_enter(self):
        self.assertEqual(key_to_keycode("ArrowUp"), keycodes.K_UP)
        self.assertEqual(key_to_keycode("Enter"), keycodes.K_RETURN)

    def test_tv_back_aliases_map_to_ac_back(self):
        # Why: webOS / Tizen / Chromium TV remotes — see platforms/pwa.md.
        for name in ("BrowserBack", "GoBack", "Back"):
            self.assertEqual(key_to_keycode(name), keycodes.K_AC_BACK, name)


if __name__ == "__main__":
    unittest.main()
