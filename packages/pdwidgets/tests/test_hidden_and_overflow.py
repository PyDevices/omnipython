# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Hidden pages leave the render walk, and text stays inside its widget."""

import unittest

from displaydev import DisplayDriver
import pdwidgets as pd

W, H = 160, 120


class _Panel(DisplayDriver):
    """A panel that keeps what it was sent, to compare with the framebuffer."""

    def __init__(self):
        self._width = W
        self._height = H
        self._rotation = 0
        self.color_depth = 16
        self._requires_byteswap = False
        self.panel = bytearray(W * H * 2)
        super().__init__(quiet=True)

    def init(self):
        pass

    def blit_rect(self, buf, x, y, w, h):
        for j in range(h):
            o = ((y + j) * W + x) * 2
            self.panel[o : o + w * 2] = buf[j * w * 2 : (j + 1) * w * 2]

    def fill_rect(self, x, y, w, h, c):
        self.blit_rect(bytes([c & 255, c >> 8]) * (w * h), x, y, w, h)

    def show(self, *args):
        pass


def _render(display):
    for _ in range(20):
        display.tick()


class TestHiddenAndOverflow(unittest.TestCase):
    def setUp(self):
        self.drv = _Panel()
        self.display = pd.Display(self.drv, None)
        self.screen = pd.Screen(self.display, bg=0x0000)

    def tearDown(self):
        self.display.deinit()

    def test_text_wider_than_its_box_is_clipped_to_it(self):
        box = pd.TextBox(self.screen, x=10, y=10, w=40, h=20, value="", fg=0xFFFF, bg=0x2945)
        _render(self.display)
        box.set_value("a long status line")
        _render(self.display)

        self.assertEqual(bytes(self.display._buffer), bytes(self.drv.panel))

    def test_label_wider_than_its_box_is_clipped_to_it(self):
        label = pd.Label(self.screen, x=10, y=40, w=40, h=16, value="", fg=0xFFFF, bg=0x2945)
        _render(self.display)
        label.set_value("a long label text")
        _render(self.display)

        self.assertEqual(bytes(self.display._buffer), bytes(self.drv.panel))

    def test_hidden_page_with_pending_children_leaves_the_walk(self):
        page = pd.Page(self.screen, bg=0x1234, visible=False)
        pd.Label(page, value="hidden", fg=0xFFFF, bg=0x1234)
        _render(self.display)

        self.assertEqual(self.display.dirty_descendants, set())
        self.assertEqual(self.display.dirty_widgets, set())

    def test_changing_a_hidden_page_does_not_bring_it_back_to_the_walk(self):
        page = pd.Page(self.screen, bg=0x1234, visible=False)
        label = pd.Label(page, value="hidden", fg=0xFFFF, bg=0x1234)
        _render(self.display)

        label.value = "still hidden"
        label.invalidate()
        self.assertEqual(self.display.dirty_descendants, set())

    def test_page_shown_later_draws_what_waited(self):
        page = pd.Page(self.screen, bg=0x1234, visible=False)
        pd.Label(page, value="late", fg=0xFFFF, bg=0x1234)
        _render(self.display)
        self.assertEqual(self.display.framebuf.pixel(80, 60), 0x0000)

        page.visible = True
        _render(self.display)

        self.assertEqual(self.display.framebuf.pixel(2, 2), 0x1234)
        self.assertEqual(bytes(self.display._buffer), bytes(self.drv.panel))
        self.assertEqual(self.display.dirty_descendants, set())


if __name__ == "__main__":
    unittest.main()
