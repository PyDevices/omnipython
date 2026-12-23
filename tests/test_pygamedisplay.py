# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Check the pixels and bulk copies used by the pygame display."""

from array import array
import importlib.util
import sys
import unittest
from unittest.mock import patch

import _env  # noqa: F401


@unittest.skipUnless(importlib.util.find_spec("pygame"), "pygame-ce is not installed")
class TestPGDisplayBlit(unittest.TestCase):
    def setUp(self):
        from displaydev import pygamedisplay

        self.pg = pygamedisplay.pg
        self.backend = pygamedisplay

    def make_display(self, width, height, **kwargs):
        display = self.backend.PGDisplay(width, height, quiet=True, **kwargs)
        self.addCleanup(display.quit)
        return display

    def assert_matches_set_at(self, display, colors, pixels, rect, reference=None):
        from displaydev import color_rgb

        x, y, w, h = rect
        if reference is None:
            reference = display._buffer.copy()
            reference.set_clip(display._buffer.get_clip())
        for i, color in enumerate(colors):
            reference.set_at((x + i % w, y + i // w), color_rgb(color))

        self.assertEqual(display.blit_rect(pixels, *rect), rect)
        self.assertFalse(display._buffer.get_locked())
        self.assertEqual(
            self.pg.image.tobytes(display._buffer, "RGB"),
            self.pg.image.tobytes(reference, "RGB"),
        )
        self.assertTrue(display._render_dirty)
        display.show()
        self.assertFalse(display._render_dirty)
        return reference

    @unittest.skipUnless(sys.byteorder == "little", "native little-endian RGB565 copy")
    def test_packed_rgb565_does_not_map_each_pixel(self):
        for width in (3, 4):
            with self.subTest(width=width):
                display = self.make_display(width, 3)
                colors = (0xF800, 0x03E0, 0x001F, 0x1234)[:width]
                row = b"".join(color.to_bytes(2, "little") for color in colors)
                pitch = display._buffer.get_pitch()
                self.assertEqual(pitch, 8)
                with patch.object(self.backend, "color_rgb", side_effect=AssertionError("per-pixel color mapping")):
                    display.blit_rect(memoryview(row * 3 + b"unused"), 0, 0, width, 3)
                with memoryview(display._buffer.get_buffer()) as surface:
                    for y in range(3):
                        self.assertEqual(surface[y * pitch : y * pitch + len(row)].tobytes(), row)
                self.assertFalse(display._buffer.get_locked())
                self.assertEqual(display.capture_rgb()[1:], (width, 3))
                display.quit()

    def test_rgb565_partial_and_clipped_blits(self):
        display = self.make_display(5, 4)
        colors = tuple((i * 0x18E7).to_bytes(2, "little") for i in range(9))
        packed = b"".join(colors)
        interleaved = bytearray(len(packed) * 2)
        interleaved[::2] = packed
        cases = (
            ((0, 0, 3, 3), packed),
            ((1, 1, 3, 3), bytearray(packed)),
            ((-1, -1, 3, 3), memoryview(interleaved)[::2]),
            ((3, 2, 3, 3), memoryview(packed + b"extra")),
            ((5, 0, 3, 3), list(packed)),
            ((2, 1, 3, 3), array("H", list(packed))),
        )
        for rect, pixels in cases:
            with self.subTest(rect=rect, layout=type(pixels)):
                self.assert_matches_set_at(display, colors, pixels, rect)
        display._buffer.set_clip((1, 1, 2, 2))
        self.assert_matches_set_at(display, colors, packed, (0, 0, 3, 3))
        self.assert_matches_set_at(display, (), b"", (0, 0, 0, 3))
        with self.assertRaises(TypeError):
            display.blit_rect(b"", 0, 0, 3, 0.0)

    def test_rgb565_rotation_uses_surface_geometry(self):
        for initial in (0, 90, 180, 270):
            with self.subTest(initial=initial):
                display = self.make_display(5, 3, rotation=initial)
                colors = tuple((i * 0x1083).to_bytes(2, "little") for i in range(15))
                pixels = b"".join(colors)
                reference = self.assert_matches_set_at(
                    display, colors, pixels, (0, 0, display.width, display.height)
                )
                for delta in (90, 180, 270):
                    rotation = (initial + delta) % 360
                    reference = self.pg.transform.rotate(reference, display.rotation - rotation)
                    display.rotation = rotation
                    self.assert_matches_set_at(
                        display, colors, pixels, (0, 0, display.width, display.height), reference
                    )
                display.quit()

    def test_rgb888_and_short_color_sequences(self):
        red, green, blue, gray = b"\xfd\x10\x08", b"\x11\xe5\x19", b"\x17\x23\xfa", b"\x38\x4f\x62"
        display = self.make_display(3, 2, color_depth=24)
        colors = (red, green, blue, gray)
        self.assert_matches_set_at(display, colors, b"".join(colors) + b"extra", (0, 0, 2, 2))
        self.assert_matches_set_at(display, colors, b"".join(colors), (2, -1, 2, 2))
        self.assert_matches_set_at(display, (red, b"\x1f\x00"), red + b"\x1f\x00", (1, 0, 2, 1))
        display.quit()

        display = self.make_display(2, 1, color_depth=32)
        self.assert_matches_set_at(display, (blue,), blue, (0, 0, 1, 1))
        with self.assertRaises(ValueError):
            display.blit_rect(blue + b"\xff", 0, 0, 1, 1)


if __name__ == "__main__":
    unittest.main()
