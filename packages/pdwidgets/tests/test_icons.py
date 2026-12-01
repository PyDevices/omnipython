# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""The shipped icons load by name, from one module per size."""

import unittest

from pdwidgets import ICON_SIZE, icon_theme
from pdwidgets._icon_load import load_framebuffer
from pdwidgets._themes import IconTheme
from pdwidgets.icons import load

SIZES = (ICON_SIZE.SMALL, ICON_SIZE.MEDIUM, ICON_SIZE.LARGE, ICON_SIZE.XLARGE)


class TestIcons(unittest.TestCase):
    def test_every_theme_icon_loads_at_every_size(self):
        names = [name[1:] for name, value in vars(IconTheme).items() if isinstance(value, str) and not name.startswith("__") and name not in ("_suffix", "_pkg")]
        self.assertTrue(names)
        for name in names:
            for size in SIZES:
                fb = load_framebuffer(icon_theme._icon(name, size))
                self.assertEqual((fb.width, fb.height), (size, size), name)

    def test_the_colour_icons_load(self):
        for stem in ("battery_full_color_24dp", "bluetooth_color_24dp", "notifications_color_24dp"):
            width, height, fmt, bitmap = load(stem)
            self.assertEqual(len(bitmap), width * height * 2, stem)

    def test_each_load_gets_its_own_buffer(self):
        first = load_framebuffer("pdwidgets.icons.add_24dp")
        second = load_framebuffer("pdwidgets.icons.add_24dp")
        self.assertIsNot(first.buffer, second.buffer)

    def test_an_icon_that_isnt_shipped_says_so(self):
        for stem in ("nope_24dp", "add_99dp"):
            with self.assertRaisesRegex(ImportError, stem):
                load(stem)


if __name__ == "__main__":
    unittest.main()
