# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""PixelFramebuffer flushes both kinds of LED strip.

MicroPython's ``neopixel.NeoPixel`` sends its buffer with ``write()``; DotStar
drivers and CircuitPython's strips use ``show()``. The framebuffer called
``show()`` only, so a MicroPython NeoPixel grid loaded and then raised
AttributeError on its first frame.
"""

from pathlib import Path
import sys
import unittest

_TESTS = Path(__file__).resolve().parent
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))
import _env  # noqa: E402,F401

from displaydev.pixeldisplay import PixelDisplay, PixelFramebuffer  # noqa: E402


class WriteStrip:
    """Like MicroPython's neopixel.NeoPixel: write(), no show()."""

    def __init__(self, n):
        self.pixels = [(0, 0, 0)] * n
        self.sent = []

    def __setitem__(self, i, v):
        self.pixels[i] = v

    def write(self):
        self.sent.append(list(self.pixels))


class ShowStrip(WriteStrip):
    """Like a DotStar or CircuitPython strip: show() as well as write()."""

    def __init__(self, n):
        super().__init__(n)
        self.shown = 0

    def show(self):
        self.shown += 1


class Flush(unittest.TestCase):
    def test_neopixel_strip_is_written(self):
        strip = WriteStrip(8)
        display = PixelDisplay(PixelFramebuffer(strip, 4, 2, alternating=False), quiet=True)
        display.fill_rect(0, 0, 1, 1, 0xF800)
        display.show()
        self.assertTrue(strip.sent)
        self.assertEqual(strip.sent[-1][0], (255, 0, 0))

    def test_a_strip_with_show_still_gets_show(self):
        strip = ShowStrip(8)
        display = PixelDisplay(PixelFramebuffer(strip, 4, 2, alternating=False), quiet=True)
        display.fill_rect(0, 0, 1, 1, 0xF800)
        display.show()
        self.assertGreater(strip.shown, 0)
        self.assertEqual(strip.sent, [])


if __name__ == "__main__":
    unittest.main()
