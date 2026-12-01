# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Tests for expanding an RGB565 color back to 8-bit channels."""

import unittest

from palettes import get_palette


class TestColorRgb(unittest.TestCase):
    def setUp(self):
        self.pal = get_palette()

    def test_primaries_come_back_whole(self):
        # Blue's bits share the low byte with green's lowest three; none of
        # them may land in green.
        self.assertEqual(self.pal.color_rgb(0xF800), (255, 0, 0))
        self.assertEqual(self.pal.color_rgb(0x07E0), (0, 255, 0))
        self.assertEqual(self.pal.color_rgb(0x001F), (0, 0, 255))

    def test_every_rgb565_value_expands_by_bit_replication(self):
        for c in range(0x10000):
            r5, g6, b5 = c >> 11, (c >> 5) & 0x3F, c & 0x1F
            expected = (r5 << 3 | r5 >> 2, g6 << 2 | g6 >> 4, b5 << 3 | b5 >> 2)
            self.assertEqual(self.pal.color_rgb(c), expected, hex(c))


if __name__ == "__main__":
    unittest.main()
