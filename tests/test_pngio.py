# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""pngio.py (omnipython-desktop): MicroPython's pngio API over Pillow.

The full round-trip test is omnipython-builds' modules/pngio/tests/
test_pngio.py, which runs unchanged on CPython against this file. What is here
is the CPython-only part: exact RGB565 round trips, and the message a desktop
without Pillow gets.
"""

import importlib
import io
import sys
import unittest

import _env  # noqa: F401

try:
    import PIL  # noqa: F401
except ImportError:
    PIL = None


@unittest.skipIf(PIL is None, "Pillow isn't installed")
class RoundTrip(unittest.TestCase):
    def test_rgb565_out_and_back(self):
        import pngio

        w, h = 37, 11
        buf = bytearray((i * 97 + 13) & 255 for i in range(w * h * 2))
        png = pngio.PngEncoder().encode(buf, w, h)
        self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
        d = pngio.PngDecoder()
        self.assertEqual(d.open(png), (w, h))
        back = bytearray(w * h * 2)
        d.decode(back)
        self.assertEqual(back, buf)

    def test_mono_hlsb_is_a_one_bit_png(self):
        import pngio

        # 10 pixels wide in a 16-pixel stride: 2 bytes a row, junk past pixel 10
        w, h, stride = 10, 3, 16
        mono = bytearray([0b10100000, 0b01111111, 0b11111111, 0b11000000, 0b00000000, 0b00111111])
        png = pngio.PngEncoder().encode(mono, w, h, format=pngio.MONO_HLSB, stride=stride)
        self.assertEqual((png[24], png[25]), (1, 0))    # bit depth 1, greyscale
        d = pngio.PngDecoder()
        self.assertEqual(d.open(png), (w, h))
        back = bytearray(w * h * 2)
        d.decode(back)
        for y in range(h):
            for x in range(w):
                on = (mono[y * 2 + (x >> 3)] >> (7 - (x & 7))) & 1
                pixel = back[2 * (y * w + x)] | back[2 * (y * w + x) + 1] << 8
                self.assertEqual(pixel, 0xFFFF if on else 0, (x, y))

    def test_alpha_lands_where_the_pixels_do(self):
        import pngio
        from PIL import Image

        out = io.BytesIO()
        Image.frombytes("LA", (2, 2), bytes((9, 0, 9, 64, 9, 128, 9, 255))).save(out, "PNG")
        d = pngio.PngDecoder()
        d.open(out.getvalue())
        pix, alpha = bytearray(5 * 4 * 2), bytearray(b"\x5a" * 20)
        with self.assertRaisesRegex(ValueError, "alpha has 12 bytes"):
            d.decode(pix, 1, 1, stride=5, alpha=bytearray(12))
        self.assertEqual(pix, bytearray(40))  # refused before anything was written
        d.decode(pix, 1, 1, stride=5, alpha=alpha)
        want = bytearray(b"\x5a" * 20)
        want[6:8], want[11:13] = bytes((0, 64)), bytes((128, 255))
        self.assertEqual(alpha, want)

    def test_decode_needs_open(self):
        import pngio

        with self.assertRaises(RuntimeError):
            pngio.PngDecoder().decode(bytearray(8))


class WithoutPillow(unittest.TestCase):
    def test_the_message_says_how_to_install_it(self):
        saved = {k: sys.modules.pop(k) for k in list(sys.modules) if k == "pngio" or k.startswith("PIL")}
        sys.modules["PIL"] = None           # import PIL now raises ImportError
        try:
            with self.assertRaises(ImportError) as cm:
                importlib.import_module("pngio")
            self.assertIn("pip install pillow", str(cm.exception))
        finally:
            sys.modules.pop("PIL", None)
            sys.modules.pop("pngio", None)
            sys.modules.update(saved)


if __name__ == "__main__":
    unittest.main()
