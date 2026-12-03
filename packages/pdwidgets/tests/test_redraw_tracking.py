# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Redraws reach moved widgets, keep raised-card siblings, and leave nothing dirty."""

import unittest

from displaydev import DisplayDriver
import pdwidgets as pd


class _Driver(DisplayDriver):
    """A 160x120 RGB565 panel whose writes go nowhere."""

    def __init__(self):
        self._width = 160
        self._height = 120
        self._rotation = 0
        self.color_depth = 16
        self._requires_byteswap = False
        super().__init__(quiet=True)

    def init(self):
        pass

    def blit_rect(self, buf, x, y, w, h):
        pass

    def fill_rect(self, x, y, w, h, c):
        pass

    def show(self, *args):
        pass


def _render(display):
    for _ in range(20):
        display.tick()


class TestRedrawTracking(unittest.TestCase):
    def setUp(self):
        self.display = pd.Display(_Driver(), None)
        self.screen = pd.Screen(self.display, bg=0x0000)

    def tearDown(self):
        self.display.deinit()

    def _pixels(self, widget):
        a = widget.area
        fb = self.display.framebuf
        return [fb.pixel(x, y) for y in range(a.y, a.y + a.h) for x in range(a.x, a.x + a.w)]

    def test_moved_hidden_page_draws_in_its_new_parent(self):
        holder = pd.Widget(self.screen, y=40, w=160, h=80, bg=0x0000)
        page = pd.Page(self.screen, bg=0xF800, visible=False)
        page.parent = holder
        page.set_position(w=holder.width, h=holder.height)
        page.visible = True
        _render(self.display)

        self.assertEqual(page.y, 40)
        self.assertFalse(page.invalidated)
        self.assertEqual(self.display.framebuf.pixel(10, 60), 0xF800)

    def test_button_redraw_keeps_raised_card_siblings(self):
        card = pd.Card(self.screen, w=160, h=120, bg=0x2945, style="raised")
        label = pd.Label(card, value="Hi", align=pd.ALIGN.TOP_LEFT, x=8, y=8, fg=0xFFFF, bg=0x2945)
        button = pd.Button(card, label="Go", x=8, y=60, w=60, h=30)
        _render(self.display)
        self.assertIn(0xFFFF, self._pixels(label))

        button.invalidate()
        _render(self.display)

        self.assertIn(0xFFFF, self._pixels(label))

    def test_nothing_is_left_dirty_after_a_frame(self):
        card = pd.Card(self.screen, w=160, h=120)
        pd.Button(card, label="Go", x=8, y=60, w=60, h=30)
        _render(self.display)

        self.assertEqual(self.display.dirty_descendants, set())
        self.assertEqual(card.dirty_descendants, set())

    def test_a_hidden_widget_leaves_nothing_dirty(self):
        badge = pd.Badge(self.screen, value="HIGH", visible=False)
        _render(self.display)
        badge.invalidate()
        _render(self.display)

        self.assertEqual(self.display.dirty_descendants, set())
        self.assertFalse(badge.invalidated)

        badge.visible = True
        _render(self.display)

        self.assertIn(badge.bg, self._pixels(badge))

    def test_refresh_sends_an_area_in_few_blits(self):
        blits = []
        drv = self.display.display_drv
        drv.blit_rect = lambda buf, x, y, w, h: blits.append((bytes(buf), x, y, w, h))
        fb = self.display.framebuf
        for y in range(120):
            for x in range(160):
                fb.pixel(x, y, (x * 7 + y * 13) & 0xFFFF)
        self.display.refresh(pd.Area(10, 5, 50, 100))
        self.display.refresh(pd.Area(0, 20, 160, 30))

        self.assertEqual([b[1:] for b in blits], [(10, 5, 50, 100), (0, 20, 160, 30)])
        buf = self.display._buffer
        for data, x, y, w, h in blits:
            rows = [bytes(buf[((y + r) * 160 + x) * 2 : ((y + r) * 160 + x + w) * 2]) for r in range(h)]
            self.assertEqual(data, b"".join(rows))

    def test_pressed_button_stays_under_an_open_dialog(self):
        page = pd.Widget(self.screen, w=160, h=120, bg=0x0000)
        button = pd.Button(page, label="Ask", x=8, y=8, w=60, h=30)
        _render(self.display)
        dialog = pd.Dialog(self.screen, "Sure?", buttons=["No", "Yes"])
        dialog.show()
        button.invalidate()
        _render(self.display)

        self.assertEqual(self.display.framebuf.pixel(10, 10), dialog.scrim)

        dialog.hide_dialog()
        _render(self.display)

        self.assertFalse(button.invalidated)

    def test_toast_centres_a_new_message(self):
        toast = pd.Toast(self.screen)
        toast.show("Saved")
        _render(self.display)

        label, pill = toast.message.area, toast.area
        self.assertEqual(label.w, toast.message.text_width())
        self.assertLessEqual(abs((label.x - pill.x) - (pill.x + pill.w - label.x - label.w)), 1)


if __name__ == "__main__":
    unittest.main()


class TestAlignChain(unittest.TestCase):
    def setUp(self):
        self.display = pd.Display(_Driver(), None)
        self.screen = pd.Screen(self.display, bg=0x0000)

    def tearDown(self):
        self.display.deinit()

    def test_long_align_chain_is_placed_without_deep_recursion(self):
        # Deeper than CPython's default recursion limit, so a recursive
        # x or y would raise here.
        rows = 1500
        prev = pd.Widget(self.screen, x=3, y=5, w=10, h=2, align=pd.ALIGN.TOP_LEFT)
        first = prev
        for _ in range(rows - 1):
            prev = pd.Widget(
                self.screen, x=1, w=10, h=2, align=pd.ALIGN.OUTER_BOTTOM, align_to=prev
            )
        self.assertEqual((first.x, first.y), (3, 5))
        self.assertEqual(prev.x, 3 + (rows - 1))
        self.assertEqual(prev.y, 5 + 2 * (rows - 1))

    def test_centred_and_right_aligned_follow_their_target(self):
        box = pd.Widget(self.screen, x=10, y=20, w=60, h=40, align=pd.ALIGN.TOP_LEFT)
        mid = pd.Widget(self.screen, w=20, h=10, align=pd.ALIGN.CENTER, align_to=box)
        right = pd.Widget(self.screen, x=-2, w=8, h=4, align=pd.ALIGN.BOTTOM_RIGHT, align_to=mid)
        self.assertEqual((mid.x, mid.y), (30, 35))
        self.assertEqual((right.x, right.y), (40, 41))
