# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""gifio.py (omnipython-desktop): MicroPython's gifio API over Pillow.

The GIFs `OnDiskGif` reads here are built a byte at a time, so what each test
expects in the bitmap comes from the GIF format and not from Pillow.
"""

import importlib
import io
import os
import struct
import sys
import tempfile
import unittest

import _env  # noqa: F401

try:
    import PIL  # noqa: F401
except ImportError:
    PIL = None

RED, GREEN, BLUE, WHITE, TEAL, CLEAR = range(6)
COLOURS = ((255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255), (9, 130, 77), (255, 0, 255))
BLACK = -1      # in an expected picture: a pixel nothing has drawn


def rgb565(index):
    """A palette entry as OnDiskGif stores it: narrowed by truncation."""
    if index == BLACK:
        return 0
    r, g, b = COLOURS[index]
    return (r >> 3) << 11 | (g >> 2) << 5 | b >> 3


def picture(indexes):
    """The bitmap bytes of a picture given as palette indexes, row by row."""
    return b"".join(struct.pack("<H", rgb565(i)) for i in indexes)


def frame(pixels, x=0, y=0, w=4, h=2, delay=10, disposal=1, transparent=None):
    """One frame of a test GIF. ``delay`` is in 1/100 s; None leaves the
    graphic control extension out."""
    assert len(pixels) == w * h
    out = b""
    if delay is not None:
        flags = disposal << 2 | (transparent is not None)
        out += b"!\xf9\x04" + struct.pack("<BHB", flags, delay, transparent or 0) + b"\x00"
    out += b"," + struct.pack("<HHHH", x, y, w, h) + b"\x00\x07"
    # Uncompressed LZW: a clear code, then up to 126 pixels as 8-bit codes.
    for at in range(0, len(pixels), 126):
        block = bytes(pixels[at:at + 126])
        out += bytes((len(block) + 1, 0x80)) + block
    return out + b"\x01\x81\x00"


def gif(*frames, width=4, height=2):
    """A GIF89a of those frames on a 4x2 canvas, with COLOURS as its palette."""
    palette = b"".join(bytes(c) for c in COLOURS).ljust(128 * 3, b"\0")
    return b"GIF89a" + struct.pack("<HH", width, height) + b"\xf6\x00\x00" + palette + b"".join(frames) + b";"


def all_of(index):
    return [index] * 8


@unittest.skipIf(PIL is None, "Pillow isn't installed")
class Reading(unittest.TestCase):
    def open(self, *frames, **size):
        import gifio

        return gifio.OnDiskGif(io.BytesIO(gif(*frames, **size)))

    def test_bitmap_is_one_black_buffer_until_the_first_frame(self):
        g = self.open(frame(all_of(TEAL)))
        self.assertEqual((g.width, g.height), (4, 2))
        self.assertIsNone(g.palette)
        bitmap = g.bitmap
        self.assertIsInstance(bitmap, bytearray)
        self.assertEqual(bitmap, bytes(4 * 2 * 2))
        g.next_frame()
        self.assertIs(g.bitmap, bitmap)
        # (9, 130, 77) narrows by truncation to 1, 32, 9
        self.assertEqual(bitmap, struct.pack("<H", 1 << 11 | 32 << 5 | 9) * 8)

    def test_transparent_pixels_keep_what_was_there(self):
        g = self.open(
            frame(all_of(RED)),
            frame([GREEN, CLEAR, CLEAR, GREEN, CLEAR, GREEN, GREEN, CLEAR], transparent=CLEAR),
        )
        g.next_frame()
        g.next_frame()
        self.assertEqual(g.bitmap, picture([GREEN, RED, RED, GREEN, RED, GREEN, GREEN, RED]))

    def test_transparent_pixels_of_the_first_frame_are_black(self):
        g = self.open(frame([RED, CLEAR, RED, CLEAR, CLEAR, RED, CLEAR, RED], transparent=CLEAR))
        g.next_frame()
        self.assertEqual(g.bitmap, picture([RED, BLACK, RED, BLACK, BLACK, RED, BLACK, RED]))

    def test_a_frame_smaller_than_the_canvas_draws_only_its_rectangle(self):
        g = self.open(frame(all_of(RED)), frame([BLUE, GREEN], x=1, y=1, w=2, h=1))
        g.next_frame()
        g.next_frame()
        self.assertEqual(g.bitmap, picture([RED, RED, RED, RED, RED, BLUE, GREEN, RED]))

    def three_frames(self, disposal):
        """Red everywhere, green on the top row's middle with ``disposal``, then one blue pixel."""
        g = self.open(
            frame(all_of(RED)),
            frame([GREEN, GREEN], x=1, y=0, w=2, h=1, disposal=disposal, transparent=CLEAR),
            frame([BLUE], x=3, y=1, w=1, h=1),
        )
        g.next_frame()
        g.next_frame()
        self.assertEqual(g.bitmap, picture([RED, GREEN, GREEN, RED, RED, RED, RED, RED]))
        g.next_frame()
        return g.bitmap

    def test_disposal_unspecified_leaves_the_frame(self):
        self.assertEqual(self.three_frames(0), picture([RED, GREEN, GREEN, RED, RED, RED, RED, BLUE]))

    def test_disposal_keep_leaves_the_frame(self):
        self.assertEqual(self.three_frames(1), picture([RED, GREEN, GREEN, RED, RED, RED, RED, BLUE]))

    def test_disposal_background_clears_the_frames_rectangle(self):
        self.assertEqual(self.three_frames(2), picture([RED, BLACK, BLACK, RED, RED, RED, RED, BLUE]))

    def test_disposal_previous_puts_back_what_the_frame_covered(self):
        self.assertEqual(self.three_frames(3), picture([RED, RED, RED, RED, RED, RED, RED, BLUE]))

    def test_single_frame(self):
        g = self.open(frame(all_of(GREEN), delay=7))
        self.assertEqual(g.frame_count, 1)
        self.assertEqual((g.duration, g.min_delay, g.max_delay), (0.07, 0.07, 0.07))
        for _ in range(3):
            self.assertEqual(g.next_frame(), 0.07)
            self.assertEqual(g.bitmap, picture(all_of(GREEN)))

    def test_delays(self):
        g = self.open(
            frame(all_of(RED), delay=5),
            frame(all_of(RED), delay=0),
            frame(all_of(RED), delay=1),
            frame(all_of(RED), delay=30),
            frame(all_of(RED), delay=None),
        )
        self.assertEqual(g.frame_count, 5)
        # What each frame asks for; zero plays as 0.1 and no delay at all as 0.
        self.assertEqual([g.next_frame() for _ in range(5)], [0.05, 0.1, 0.01, 0.3, 0.0])
        # The totals count a delay under 0.02 as 0.02 and skip a frame with none.
        self.assertEqual(g.min_delay, 0.02)
        self.assertEqual(g.max_delay, 0.3)
        self.assertAlmostEqual(g.duration, 0.05 + 0.02 + 0.02 + 0.3)

    def test_no_delays_at_all(self):
        g = self.open(frame(all_of(RED), delay=None), frame(all_of(BLUE), delay=None))
        self.assertEqual((g.frame_count, g.duration, g.min_delay, g.max_delay), (2, 0.0, 0.0, 0.0))

    def test_after_the_last_frame_comes_the_first_on_a_cleared_bitmap(self):
        g = self.open(
            frame([GREEN, GREEN], x=0, y=0, w=2, h=1, delay=4),
            frame([BLUE, BLUE, BLUE, BLUE], x=0, y=1, w=4, h=1, delay=9),
        )
        first = picture([GREEN, GREEN, BLACK, BLACK, BLACK, BLACK, BLACK, BLACK])
        second = picture([GREEN, GREEN, BLACK, BLACK, BLUE, BLUE, BLUE, BLUE])
        for _ in range(3):
            self.assertEqual(g.next_frame(), 0.04)
            self.assertEqual(g.bitmap, first)
            self.assertEqual(g.next_frame(), 0.09)
            self.assertEqual(g.bitmap, second)

    def test_a_canvas_bigger_than_one_block(self):
        w, h = 20, 15
        pixels = [(x + y) % 5 for y in range(h) for x in range(w)]
        g = self.open(frame(pixels, w=w, h=h), width=w, height=h)
        g.next_frame()
        self.assertEqual(g.bitmap, picture(pixels))

    def test_a_frame_past_the_canvas_edge_is_cropped(self):
        g = self.open(frame(all_of(RED)), frame([BLUE] * 6, x=3, y=1, w=3, h=2))
        g.next_frame()
        g.next_frame()
        self.assertEqual(g.bitmap, picture([RED, RED, RED, RED, RED, RED, RED, BLUE]))

    def test_a_frame_with_its_own_colours(self):
        # A local table of two colours: the frame's index 1 is its own yellow.
        own = (
            b"!\xf9\x04\x04\x0a\x00\x00\x00" + b"," + struct.pack("<HHHHB", 1, 0, 2, 1, 0x80)
            + bytes((0, 0, 0, 255, 255, 0)) + b"\x07\x03\x80\x01\x00\x01\x81\x00"
        )
        g = self.open(frame(all_of(RED)), own)
        g.next_frame()
        g.next_frame()
        yellow, black = struct.pack("<H", 0xFFE0), bytes(2)
        self.assertEqual(g.bitmap, picture([RED]) + yellow + black + picture([RED] * 5))

    def test_a_compressed_gif_from_pillow(self):
        import gifio
        from PIL import Image

        w, h = 31, 17
        frames = [
            Image.frombytes(
                "RGB", (w, h),
                b"".join(bytes(((x * 8 + n * 40) & 255, y * 15, (x ^ y) * 8)) for y in range(h) for x in range(w)),
            )
            for n in range(3)
        ]
        out = io.BytesIO()
        frames[0].save(out, "GIF", save_all=True, append_images=frames[1:], duration=[30, 60, 90], loop=0)
        shown = Image.open(io.BytesIO(out.getvalue()))
        with gifio.OnDiskGif(io.BytesIO(out.getvalue())) as g:
            self.assertEqual((g.width, g.height, g.frame_count), (w, h, 3))
            self.assertEqual((g.min_delay, g.max_delay), (0.03, 0.09))
            self.assertAlmostEqual(g.duration, 0.18)
            for n, delay in enumerate((0.03, 0.06, 0.09)):
                self.assertEqual(g.next_frame(), delay)
                shown.seek(n)
                rgb = shown.convert("RGB").tobytes()
                want = b"".join(
                    struct.pack("<H", (rgb[i] >> 3) << 11 | (rgb[i + 1] >> 2) << 5 | rgb[i + 2] >> 3)
                    for i in range(0, len(rgb), 3)
                )
                self.assertEqual(g.bitmap, want, n)

    def test_deinit(self):
        g = self.open(frame(all_of(RED)))
        g.next_frame()
        g.deinit()
        g.deinit()
        for name in ("width", "height", "bitmap", "palette", "duration", "frame_count", "min_delay", "max_delay"):
            with self.assertRaises(ValueError, msg=name):
                getattr(g, name)
        with self.assertRaises(ValueError):
            g.next_frame()

    def test_context_manager_deinits(self):
        with self.open(frame(all_of(RED))) as g:
            g.next_frame()
            self.assertEqual(g.bitmap, picture(all_of(RED)))
        with self.assertRaises(ValueError):
            g.bitmap

    def test_a_path_or_a_binary_file(self):
        import gifio

        data = gif(frame(all_of(BLUE)))
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "blue.gif")
            with open(path, "wb") as f:
                f.write(data)
            with gifio.OnDiskGif(path) as g:
                g.next_frame()
                self.assertEqual(g.bitmap, picture(all_of(BLUE)))
            with open(path, "rb") as f:
                f.read(10)      # it reads from the start wherever the file is
                with gifio.OnDiskGif(f) as g:
                    g.next_frame()
                    self.assertEqual(g.bitmap, picture(all_of(BLUE)))
            with open(path, "r", errors="replace") as text:
                with self.assertRaises(TypeError):
                    gifio.OnDiskGif(text)
        with self.assertRaises(TypeError):
            gifio.OnDiskGif(data)

    def test_not_a_gif(self):
        import gifio

        for junk in (b"", b"GIF", b"\x89PNG\r\n\x1a\n" + bytes(64), bytes(range(256))):
            with self.assertRaises(ValueError):
                gifio.OnDiskGif(io.BytesIO(junk))

    def test_a_gif_cut_short(self):
        import gifio

        w, h = 20, 15
        whole = gif(frame([RED] * (w * h), w=w, h=h), frame([BLUE] * (w * h), w=w, h=h), width=w, height=h)
        cut = whole[: len(whole) - 200]         # inside the second frame's pixels
        with self.assertRaises(ValueError):
            g = gifio.OnDiskGif(io.BytesIO(cut))
            g.next_frame()
            g.next_frame()


@unittest.skipIf(PIL is None, "Pillow isn't installed")
class Writing(unittest.TestCase):
    W, H = 3, 2
    # Colours the writer's palette holds exactly, so they come back unchanged.
    EXACT = (0xF800, 0x07E0, 0x001F, 0xFFFF, 0x0000, 0xF81F)

    def write(self, colorspace, frames, **options):
        import gifio

        out = io.BytesIO()
        with gifio.GifWriter(out, self.W, self.H, colorspace, **options) as writer:
            for bitmap, delay in frames:
                if delay is None:
                    writer.add_frame(bitmap)
                else:
                    writer.add_frame(bitmap, delay)
        return out.getvalue()

    def read(self, data):
        """Each frame's bitmap and delay, read back with OnDiskGif."""
        import gifio

        with gifio.OnDiskGif(io.BytesIO(data)) as g:
            self.assertEqual((g.width, g.height), (self.W, self.H))
            return [(g.next_frame(), bytes(g.bitmap)) for _ in range(g.frame_count)]

    def test_rgb565_round_trip(self):
        import gifio

        one = struct.pack("<6H", *self.EXACT)
        two = struct.pack("<6H", *reversed(self.EXACT))
        data = self.write(gifio.RGB565, [(one, None), (two, 0.25), (one, 0)])
        self.assertEqual(self.read(data), [(0.1, one), (0.25, two), (0.0, one)])

    def test_rgb565_swapped_round_trip(self):
        import gifio

        one = struct.pack(">6H", *self.EXACT)
        data = self.write(gifio.RGB565_SWAPPED, [(one, None)])
        self.assertEqual(self.read(data), [(0.1, struct.pack("<6H", *self.EXACT))])
        self.assertEqual(data, self.write(gifio.RGB565, [(struct.pack("<6H", *self.EXACT), None)]))

    def test_l8_round_trip(self):
        import gifio

        self.assertEqual(gifio.GS8, gifio.L8)
        data = self.write(gifio.L8, [(bytes((0, 255, 128, 129, 0, 255)), None)])
        # 128 and 129 share one of the 128 greys, which is 129: 16, 32, 16 in RGB565.
        self.assertEqual(self.read(data), [(0.1, struct.pack("<6H", 0, 0xFFFF, 0x8410, 0x8410, 0, 0xFFFF))])

    def test_colours_narrow_to_the_fixed_palette(self):
        import gifio

        # 16, 32, 16 becomes palette entry (170, 146, 170), which reads back as 21, 36, 21.
        data = self.write(gifio.RGB565, [(struct.pack("<6H", *[0x8410] * 6), None)])
        self.assertEqual(self.read(data), [(0.1, struct.pack("<6H", *[21 << 11 | 36 << 5 | 21] * 6))])

    def test_dither_changes_colours_between_palette_entries_only(self):
        import gifio

        grey = struct.pack("<6H", *[0x8410] * 6)
        plain = self.write(gifio.RGB565, [(grey, None)])
        dithered = self.write(gifio.RGB565, [(grey, None)], dither=True)
        self.assertNotEqual(dithered, plain)
        self.assertEqual(len(self.read(dithered)), 1)
        exact = struct.pack("<6H", 0, 0, 0, 0, 0, 0)
        self.assertEqual(self.write(gifio.RGB565, [(exact, None)], dither=True), self.write(gifio.RGB565, [(exact, None)]))
        greys = bytes(range(0, 240, 40))
        self.assertEqual(self.write(gifio.L8, [(greys, None)], dither=True), self.write(gifio.L8, [(greys, None)]))

    def test_the_bytes_are_circuitpythons(self):
        import gifio

        out = io.BytesIO()
        writer = gifio.GifWriter(out, 2, 1, gifio.RGB565)
        writer.add_frame(struct.pack("<2H", 0xF800, 0x07FF), 0.5)
        writer.deinit()
        data = out.getvalue()
        self.assertEqual(data[:13], b"GIF89a\x02\x00\x01\x00\xf6\x00\x00")
        table = data[13:13 + 384]
        self.assertEqual(table[:6], bytes((0, 0, 0, 0, 0, 85)))
        self.assertEqual(table[4 * 3:5 * 3], bytes((0, 36, 0)))
        self.assertEqual(table[-3:], bytes((255, 255, 255)))
        self.assertEqual(
            data[13 + 384:],
            b"!\xff\x0bNETSCAPE2.0\x03\x01\x00\x00\x00"         # play forever
            b"!\xf9\x04\x04\x32\x00\x00\x00"                    # 50/100 s, keep the frame
            b",\x00\x00\x00\x00\x02\x00\x01\x00\x00\x07"        # 2x1 at 0, 0; 7-bit codes
            b"\x03\x80\x60\x1f"                                 # clear, red, green and blue
            b"\x01\x81\x00"                                     # end of the picture
            b";",
        )

    def test_loop_on_and_off(self):
        import gifio
        from PIL import Image

        bitmap = bytes(self.W * self.H * 2)
        looping = self.write(gifio.RGB565, [(bitmap, None), (bitmap, None)])
        once = self.write(gifio.RGB565, [(bitmap, None), (bitmap, None)], loop=False)
        self.assertIn(b"NETSCAPE2.0", looping)
        self.assertNotIn(b"NETSCAPE2.0", once)
        self.assertEqual(Image.open(io.BytesIO(looping)).info.get("loop"), 0)
        self.assertNotIn("loop", Image.open(io.BytesIO(once)).info)
        for data in (looping, once):
            image = Image.open(io.BytesIO(data))
            self.assertEqual((image.size, image.n_frames), ((self.W, self.H), 2))

    def test_a_frame_bigger_than_one_block(self):
        import gifio
        from PIL import Image

        w, h = 40, 30
        bitmap = struct.pack("<%dH" % (w * h), *[self.EXACT[(x + y) % 6] for y in range(h) for x in range(w)])
        out = io.BytesIO()
        with gifio.GifWriter(out, w, h, gifio.RGB565) as writer:
            writer.add_frame(bitmap)
            writer.add_frame(bitmap, 655)
        with gifio.OnDiskGif(io.BytesIO(out.getvalue())) as g:
            self.assertEqual((g.width, g.height, g.frame_count), (w, h, 2))
            self.assertEqual(g.next_frame(), 0.1)
            self.assertEqual(g.bitmap, bitmap)
            self.assertEqual(g.next_frame(), 655.0)
        image = Image.open(io.BytesIO(out.getvalue()))
        image.seek(1)
        self.assertEqual(image.convert("RGB").getpixel((1, 0)), (0, 255, 0))

    def test_a_path_is_closed_and_a_file_is_left_open(self):
        import gifio

        bitmap = bytes(self.W * self.H)
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "out.gif")
            writer = gifio.GifWriter(path, self.W, self.H, gifio.L8)
            writer.add_frame(bitmap)
            writer.deinit()
            writer.deinit()
            with open(path, "rb") as f:
                written = f.read()
        self.assertEqual(written[-1:], b";")
        out = io.BytesIO()
        with gifio.GifWriter(out, self.W, self.H, gifio.L8) as writer:
            writer.add_frame(bitmap)
        self.assertFalse(out.closed)
        self.assertEqual(out.getvalue(), written)

    def test_what_it_refuses(self):
        import gifio

        out = io.BytesIO()
        with self.assertRaises(TypeError):
            gifio.GifWriter(out, self.W, self.H, 3)
        with self.assertRaises(TypeError):
            gifio.GifWriter(io.StringIO(), self.W, self.H, gifio.RGB565)
        self.assertEqual(out.getvalue(), b"")
        writer = gifio.GifWriter(out, self.W, self.H, gifio.RGB565)
        with self.assertRaises(IndexError):
            writer.add_frame(bytes(self.W * self.H * 2 - 1))
        with self.assertRaises(ValueError):
            writer.add_frame(bytes(self.W * self.H * 2), 656)
        with self.assertRaises(ValueError):
            writer.add_frame(bytes(self.W * self.H * 2), -1)
        writer.deinit()
        with self.assertRaises(ValueError):
            writer.add_frame(bytes(self.W * self.H * 2))


class WithoutPillow(unittest.TestCase):
    def test_the_message_says_how_to_install_it(self):
        saved = {k: sys.modules.pop(k) for k in list(sys.modules) if k == "gifio" or k.startswith("PIL")}
        sys.modules["PIL"] = None           # import PIL now raises ImportError
        try:
            with self.assertRaises(ImportError) as cm:
                importlib.import_module("gifio")
            self.assertIn("pip install pillow", str(cm.exception))
        finally:
            sys.modules.pop("PIL", None)
            sys.modules.pop("gifio", None)
            sys.modules.update(saved)


if __name__ == "__main__":
    unittest.main()
