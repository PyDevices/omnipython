# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Tests for ``displaydev.fbdisplay.FBDisplay``.

A `_support.FakeFrameBuffer` stands in for a real CircuitPython
framebuffer so the pixel-pushing paths can be checked byte-for-byte.
"""

import unittest

import _env  # noqa: F401
import _mprun
from _support import FakeFrameBuffer, make_fbdisplay, make_u16_fbdisplay, quiet


class TestFBDisplayDrawing(unittest.TestCase):
    def test_fill_rect_writes_little_endian(self):
        d, fb = make_fbdisplay(4, 2)
        # 0xF800 -> little-endian bytes 0x00, 0xF8
        d.fill_rect(0, 0, 2, 1, 0xF800)
        self.assertEqual(bytes(fb.data[:8]), b"\x00\xf8\x00\xf8\x00\x00\x00\x00")

    def test_fill_rect_returns_bounds(self):
        d, _ = make_fbdisplay(8, 8)
        self.assertEqual(d.fill_rect(1, 2, 3, 4, 0x1234), (1, 2, 3, 4))

    def test_fill_covers_whole_buffer(self):
        d, fb = make_fbdisplay(4, 4)
        d.fill(0xFFFF)
        self.assertEqual(bytes(fb.data), b"\xff\xff" * 16)

    def test_pixel_sets_single_cell(self):
        d, fb = make_fbdisplay(4, 4)
        d.pixel(1, 0, 0x07E0)  # green -> little-endian 0xE0, 0x07
        self.assertEqual(bytes(fb.data[2:4]), b"\xe0\x07")
        # neighbouring pixels untouched
        self.assertEqual(bytes(fb.data[0:2]), b"\x00\x00")
        self.assertEqual(bytes(fb.data[4:6]), b"\x00\x00")

    def test_blit_rect_copies_source(self):
        d, fb = make_fbdisplay(4, 2)
        src = bytearray(b"\x01\x02\x03\x04")  # 2 pixels wide, 1 tall
        d.blit_rect(src, 0, 0, 2, 1)
        self.assertEqual(bytes(fb.data[:4]), b"\x01\x02\x03\x04")

    def test_blit_rect_rejects_out_of_range(self):
        d, _ = make_fbdisplay(4, 2)
        with self.assertRaises(ValueError):
            d.blit_rect(bytearray(2), 3, 0, 2, 1)  # runs off the right edge

    def test_blit_rect_rejects_wrong_buffer_size(self):
        d, _ = make_fbdisplay(4, 2)
        with self.assertRaises(ValueError):
            d.blit_rect(bytearray(2), 0, 0, 2, 1)  # needs 4 bytes, got 2

    def test_show_refreshes_backing_framebuffer(self):
        d, fb = make_fbdisplay(4, 2)
        self.assertEqual(fb.refresh_count, 0)
        d.show()
        d.show()
        self.assertEqual(fb.refresh_count, 2)


class TestFBDisplayRotation(unittest.TestCase):
    def test_says_it_cant_rotate(self):
        d, _ = make_fbdisplay(4, 8)
        self.assertFalse(d.can_rotate)

    def test_rotation_swaps_the_size_but_not_the_framebuffer(self):
        # Why it says so: turned to 90, a blit as wide as the new width runs
        # past the framebuffer's own rows.
        d, fb = make_fbdisplay(4, 8)
        with quiet():
            d.rotation = 90
        self.assertEqual((d.width, d.height), (8, 4))
        d.blit_rect(bytearray(b"\x01\x02" * 8), 0, 0, 8, 1)
        self.assertEqual(bytes(fb.data[:16]), b"\x01\x02" * 8)  # two panel rows, not one


class TestFBDisplayByteswap(unittest.TestCase):
    def test_byteswap_buffer_swaps_when_enabled(self):
        # reverse_bytes_in_word=True -> requires_byteswap and auto byteswap on
        d, fb = make_fbdisplay(4, 2, reverse_bytes_in_word=True)
        self.assertTrue(d.requires_byteswap)
        self.assertTrue(d._auto_byteswap)
        src = bytearray(b"\x01\x02\x03\x04")
        d.blit_rect(src, 0, 0, 2, 1)
        # blit_rect byteswaps the source in place before copying
        self.assertEqual(bytes(fb.data[:4]), b"\x02\x01\x04\x03")

    def test_fill_rect_big_endian_when_byteswap_enabled(self):
        d, fb = make_fbdisplay(4, 2, reverse_bytes_in_word=True)
        d.fill_rect(0, 0, 1, 1, 0xF800)  # big-endian bytes 0xF8, 0x00
        self.assertEqual(bytes(fb.data[:2]), b"\xf8\x00")


class TestBlitTransparent(unittest.TestCase):
    def test_skips_key_colored_pixels(self):
        d, fb = make_fbdisplay(4, 1)
        nonkey = b"\x34\x12"  # 0x1234
        key = b"\x00\x00"  # transparent color key 0x0000
        buf = bytearray(nonkey + key + nonkey + key)
        result = d.blit_transparent(buf, 0, 0, 4, 1, 0x0000)
        self.assertEqual(result, (0, 0, 4, 1))
        # only columns 0 and 2 written; columns 1 and 3 stay transparent
        self.assertEqual(bytes(fb.data), nonkey + key + nonkey + key)


class TestFBDisplayU16Buffer(unittest.TestCase):
    """Qualia / DotClockFramebuffer path: memoryview length == pixel count."""

    def test_detects_u16_and_byte_view(self):
        d, _ = make_u16_fbdisplay(4, 2)
        self.assertTrue(d._buffer_u16)
        self.assertIsNotNone(d._pixel_bytes)
        self.assertEqual(len(d._buffer), 8)
        self.assertEqual(len(d._pixel_bytes), 16)

    def test_blit_rect_bulk_copy_matches_bytes(self):
        d, fb = make_u16_fbdisplay(4, 2)
        src = bytearray(b"\x01\x02\x03\x04\x05\x06\x07\x08")
        d.blit_rect(src, 0, 0, 4, 1)
        # little-endian uint16 words from the byte stream
        self.assertEqual(list(fb.data[:4]), [0x0201, 0x0403, 0x0605, 0x0807])

    def test_blit_rect_full_frame(self):
        d, fb = make_u16_fbdisplay(4, 2)
        src = bytearray(range(16))
        d.blit_rect(src, 0, 0, 4, 2)
        self.assertEqual(bytes(memoryview(fb.data).cast("B")), bytes(src))

    def test_fill_rect_via_byte_view(self):
        d, fb = make_u16_fbdisplay(4, 2)
        d.fill_rect(0, 0, 2, 1, 0xF800)
        self.assertEqual(fb.data[0], 0xF800)
        self.assertEqual(fb.data[1], 0xF800)
        self.assertEqual(fb.data[2], 0)

    def test_framebuffers_length_is_in_bytes(self):
        # LVGL's DIRECT mode checks the buffer against width * height * 2 and
        # asserts when given the element count.
        d, _ = make_u16_fbdisplay(4, 2)
        buf, second, nbytes, stride = d.framebuffers()
        self.assertIsNone(second)
        self.assertEqual(nbytes, 16)
        self.assertEqual(len(memoryview(buf)), 16)
        self.assertEqual(stride, 8)

    def test_framebuffers_returns_the_same_tuple(self):
        # GUIs ask every frame; a new tuple each time is garbage on MicroPython.
        d, _ = make_u16_fbdisplay(4, 2)
        self.assertIs(d.framebuffers(), d.framebuffers())


class _DualFrameBuffer(FakeFrameBuffer):
    """Two panel buffers whose framebuffers() swaps paint order like DotClockFramebuffer.

    With ``reuse`` it hands back one cached tuple per order, as the native
    driver does; without it, a new tuple every call, as older firmware does.
    """

    def __init__(self, width, height, reuse=True):
        super().__init__(width, height)
        self.row_stride = width * 2
        self.bufs = (bytearray(width * height * 2), bytearray(width * height * 2))
        self.back = 0
        self.reuse = reuse
        self.orders = ((self.bufs[0], self.bufs[1]), (self.bufs[1], self.bufs[0]))

    def framebuffers(self):
        if self.reuse:
            return self.orders[self.back]
        return (self.bufs[self.back], self.bufs[1 - self.back])


class TestFBDisplayDualBuffers(unittest.TestCase):
    def _display(self, reuse):
        from displaydev.fbdisplay import FBDisplay

        fb = _DualFrameBuffer(4, 2, reuse)
        with quiet():
            return FBDisplay(fb), fb

    def test_back_buffer_comes_first(self):
        for reuse in (True, False):
            d, fb = self._display(reuse)
            for back in (0, 1, 0, 1):
                fb.back = back
                b0, b1, nbytes, stride = d.framebuffers()
                self.assertIs(b0, fb.bufs[back])
                self.assertIs(b1, fb.bufs[1 - back])
                self.assertEqual((nbytes, stride), (16, 8))

    def test_each_order_reuses_its_tuple(self):
        d, fb = self._display(True)
        first = d.framebuffers()
        fb.back = 1
        second = d.framebuffers()
        self.assertIsNot(first, second)
        fb.back = 0
        self.assertIs(d.framebuffers(), first)
        fb.back = 1
        self.assertIs(d.framebuffers(), second)


class TestFBDisplaySharing(unittest.TestCase):
    def test_shares_the_framebuffer_on_its_own(self):
        d, _ = make_fbdisplay(4, 2)
        self.assertTrue(d.share_framebuffer)

    def test_not_shared_when_a_display_composites_it(self):
        # A framebufferio.FramebufferDisplay owns the scanout buffer; a GUI
        # painting it directly would race the display's own refresh.
        from _support import FakeFrameBuffer, quiet

        from displaydev.fbdisplay import FBDisplay

        class _Display:
            auto_refresh = True

        with quiet():
            d = FBDisplay(FakeFrameBuffer(4, 2), display=_Display())
        self.assertFalse(d.share_framebuffer)


class TestFBDisplayBitmapKwargs(unittest.TestCase):
    def test_accepts_bitmap_without_bitmaptools(self):
        # bitmaptools missing → falls back to raw buffer path; must not crash.
        from _support import FakeFrameBuffer, quiet

        from displaydev.fbdisplay import FBDisplay

        fb2 = FakeFrameBuffer(4, 2)

        class _DummyBitmap:
            pass

        with quiet():
            disp = FBDisplay(fb2, bitmap=_DummyBitmap())
        self.assertIsNone(disp._bitmaptools)
        src = bytearray(b"\x01\x02\x03\x04")
        disp.blit_rect(src, 0, 0, 2, 1)
        self.assertEqual(bytes(fb2.data[:4]), b"\x01\x02\x03\x04")


class TestBlitRectBufferTypes(unittest.TestCase):
    def test_an_offheap_buffer_blits_on_micropython(self):
        interpreter = _mprun.need_micropython(self)
        script = (
            "from offheap import Buffer\n"
            "from displaydev.fbdisplay import FBDisplay\n"
            "class FB(bytearray):\n"
            "    width = 4\n"
            "    height = 2\n"
            "    def refresh(self): pass\n"
            "fb = FB(16)\n"
            "d = FBDisplay(fb)\n"
            "src = Buffer(16)\n"
            "view = memoryview(src)\n"
            "for i in range(16): view[i] = i + 1\n"
            "d.blit_rect(src, 0, 0, 4, 2)\n"
            "d.blit_rect(Buffer(8), 1, 0, 2, 2)\n"
            "print('BLIT', bytes(fb).hex())\n"
        )
        probe = _mprun.run([interpreter, "-c", "import offheap"], timeout=30, env={"MICROPYPATH": str(_mprun.LIB) + ":.frozen"})
        if probe.returncode:
            self.skipTest("this MicroPython has no offheap module")
        result = _mprun.run([interpreter, "-c", script], timeout=60, env={"MICROPYPATH": str(_mprun.LIB) + ":.frozen"})
        self.assertIn("BLIT", result.stdout, result.stdout + result.stderr)



class _StoreWatch:
    """A frame view that fails any slice store with frame left after it.

    MicroPython moves everything after a slice it stores into, even when the
    length doesn't change, so such a store costs a copy of the rest of the
    frame however few bytes it writes.
    """

    def __init__(self, view):
        self.view = view

    def __len__(self):
        return len(self.view)

    def __getitem__(self, key):
        part = self.view[key]
        return _StoreWatch(part) if isinstance(key, slice) else part

    def __setitem__(self, key, value):
        if isinstance(key, slice):
            stop = len(self.view) if key.stop is None else key.stop
            if stop < len(self.view):
                raise AssertionError("a store left %d bytes after it" % (len(self.view) - stop))
        self.view[key] = value


class TestStoresLeaveNothingAfterThem(unittest.TestCase):
    def setUp(self):
        self.d, self.fb = make_fbdisplay(16, 8)
        self.d._pixel_bytes = _StoreWatch(self.d._pixel_bytes)

    def test_blit_rect(self):
        self.d.blit_rect(bytes(range(4 * 2 * 2)), 2, 1, 4, 2)
        self.assertEqual(bytes(self.fb.data[(16 + 2) * 2 : (16 + 6) * 2]), bytes(range(8)))
        self.assertEqual(bytes(self.fb.data[(32 + 2) * 2 : (32 + 6) * 2]), bytes(range(8, 16)))

    def test_full_width_blit_rect(self):
        self.d.blit_rect(b"\x01" * (16 * 2 * 2), 0, 1, 16, 2)
        self.assertEqual(bytes(self.fb.data[32:96]), b"\x01" * 64)

    def test_fill_rect(self):
        self.d.fill_rect(2, 1, 4, 2, 0x1234)
        self.assertEqual(bytes(self.fb.data[(16 + 2) * 2 : (16 + 6) * 2]), b"\x34\x12" * 4)

    def test_full_width_fill_rect(self):
        self.d.fill_rect(0, 1, 16, 2, 0x1234)
        self.assertEqual(bytes(self.fb.data[32:96]), b"\x34\x12" * 32)

if __name__ == "__main__":
    unittest.main()
