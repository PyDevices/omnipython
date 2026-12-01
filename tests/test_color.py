# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Tests for the color helpers and ``alloc_buffer`` in ``displaydev``."""

from pathlib import Path
import re
import unittest

import _env

from displaydev import (
    alloc_buffer,
    color332,
    color565,
    color565_swapped,
    color_rgb,
)


class TestColor565(unittest.TestCase):
    def test_primary_colors(self):
        self.assertEqual(color565(0, 0, 0), 0x0000)
        self.assertEqual(color565(255, 255, 255), 0xFFFF)
        self.assertEqual(color565(255, 0, 0), 0xF800)
        self.assertEqual(color565(0, 255, 0), 0x07E0)
        self.assertEqual(color565(0, 0, 255), 0x001F)

    def test_accepts_sequence(self):
        self.assertEqual(color565((255, 255, 255)), 0xFFFF)
        self.assertEqual(color565([255, 0, 0]), 0xF800)

    def test_extra_sequence_items_ignored(self):
        # a 4-tuple (e.g. RGBA) keeps only the first three components
        self.assertEqual(color565((255, 0, 0, 99)), 0xF800)

    def test_result_fits_in_16_bits(self):
        self.assertEqual(color565(255, 255, 255) & ~0xFFFF, 0)


class TestColor565Swapped(unittest.TestCase):
    def test_is_byte_swap_of_color565(self):
        for rgb in [(0, 0, 0), (255, 255, 255), (255, 0, 0), (12, 34, 56)]:
            c = color565(*rgb)
            expected = ((c & 0xFF) << 8) | ((c & 0xFF00) >> 8)
            self.assertEqual(color565_swapped(*rgb), expected)

    def test_accepts_sequence(self):
        self.assertEqual(color565_swapped((255, 0, 0)), color565_swapped(255, 0, 0))


class TestColor332(unittest.TestCase):
    def test_primary_colors(self):
        self.assertEqual(color332(0, 0, 0), 0x00)
        self.assertEqual(color332(255, 255, 255), 0xFF)
        self.assertEqual(color332(255, 0, 0), 0xE0)
        self.assertEqual(color332(0, 255, 0), 0x1C)
        self.assertEqual(color332(0, 0, 255), 0x03)

    def test_result_fits_in_8_bits(self):
        self.assertEqual(color332(255, 255, 255) & ~0xFF, 0)


class TestColorRgb(unittest.TestCase):
    def test_int_extremes(self):
        self.assertEqual(color_rgb(0x0000), (0, 0, 0))
        self.assertEqual(color_rgb(0xFFFF), (255, 255, 255))

    def test_passthrough_three_tuple(self):
        self.assertEqual(color_rgb((10, 20, 30)), (10, 20, 30))

    def test_two_byte_sequence(self):
        # same low/high bytes as the int form of pure red (0xF800)
        self.assertEqual(color_rgb(bytes((0x00, 0xF8))), (255, 0, 0))

    def test_round_trips_black_and_white_exactly(self):
        self.assertEqual(color_rgb(color565(0, 0, 0)), (0, 0, 0))
        self.assertEqual(color_rgb(color565(255, 255, 255)), (255, 255, 255))

    def test_primaries_round_trip_exactly(self):
        # Each channel's top bits are copied into the bits below them, so full
        # red, green and blue come back as 255, and no channel picks up bits
        # from the one beside it in the shared low byte.
        self.assertEqual(color_rgb(color565(255, 0, 0)), (255, 0, 0))
        self.assertEqual(color_rgb(color565(0, 255, 0)), (0, 255, 0))
        self.assertEqual(color_rgb(color565(0, 0, 255)), (0, 0, 255))

    def test_every_rgb565_value_expands_by_bit_replication(self):
        for c in range(0x10000):
            r5, g6, b5 = c >> 11, (c >> 5) & 0x3F, c & 0x1F
            expected = (r5 << 3 | r5 >> 2, g6 << 2 | g6 >> 4, b5 << 3 | b5 >> 2)
            self.assertEqual(color_rgb(c), expected, hex(c))
            self.assertEqual(color_rgb(bytes((c & 0xFF, c >> 8))), expected, hex(c))


class TestWebCanvasBlit(unittest.TestCase):
    def test_javascript_expansion_matches_color_rgb(self):
        # The browser canvas expands RGB565 in JavaScript, with the same bit
        # operations as color_rgb; these lines are valid Python too.
        src = (Path(_env.ROOT) / "lib/displaydev/_webcanvas.py").read_text()
        exprs = dict(re.findall(r"const ([rgb]) = (.+);", src))
        self.assertEqual(sorted(exprs), ["b", "g", "r"])
        code = {k: compile(v, k, "eval") for k, v in exprs.items()}
        for c in range(0x10000):
            env = {"lo": c & 0xFF, "hi": c >> 8}
            got = tuple(eval(code[k], env) for k in "rgb")
            self.assertEqual(got, color_rgb(c), hex(c))


class TestAllocBuffer(unittest.TestCase):
    def test_size_and_zeroed(self):
        buf = alloc_buffer(16)
        self.assertEqual(len(buf), 16)
        self.assertEqual(bytes(buf), b"\x00" * 16)

    def test_is_writable_memoryview(self):
        buf = alloc_buffer(4)
        self.assertIsInstance(buf, memoryview)
        buf[0] = 0xAB
        self.assertEqual(buf[0], 0xAB)


if __name__ == "__main__":
    unittest.main()
