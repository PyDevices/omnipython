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


def frame(pixels, x=0, y=0, w=4, h=2, delay=10, disposal=1, transparent=None, own=None):
    """One frame of a test GIF. ``delay`` is in 1/100 s; None leaves the
    graphic control extension out. ``own`` is a colour table of its own, as
    eight (r, g, b)."""
    out = b""
    if delay is not None:
        flags = disposal << 2 | (transparent is not None)
        out += b"!\xf9\x04" + struct.pack("<BHB", flags, delay, transparent or 0) + b"\x00"
    out += b"," + struct.pack("<HHHH", x, y, w, h)
    out += b"\x82" + b"".join(bytes(c) for c in own) if own else b"\x00"
    out += b"\x07"
    # Uncompressed LZW: a clear code, then up to 126 pixels as 8-bit codes.
    for at in range(0, len(pixels), 126):
        block = bytes(pixels[at:at + 126])
        out += bytes((len(block) + 1, 0x80)) + block
    return out + b"\x01\x81\x00"


def gif(*frames, width=4, height=2, background=0, end=b";"):
    """A GIF89a of those frames on a 4x2 canvas, with COLOURS as its palette."""
    palette = b"".join(bytes(c) for c in COLOURS).ljust(128 * 3, b"\0")
    header = b"GIF89a" + struct.pack("<HHBBB", width, height, 0xF6, background, 0)
    return header + palette + b"".join(frames) + end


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

    def three_frames(self, disposal, transparent=CLEAR, own=None, background=0):
        """Red everywhere, green on the top row's middle with ``disposal``, then one blue pixel."""
        g = self.open(
            frame(all_of(RED)),
            frame([GREEN, GREEN], x=1, y=0, w=2, h=1, disposal=disposal, transparent=transparent, own=own),
            frame([BLUE], x=3, y=1, w=1, h=1),
            background=background,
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

    def test_disposal_background_of_a_frame_with_a_transparent_colour_leaves_black(self):
        want = picture([RED, BLACK, BLACK, RED, RED, RED, RED, BLUE])
        self.assertEqual(self.three_frames(2), want)
        self.assertEqual(self.three_frames(2, background=TEAL), want)

    def test_disposal_background_of_a_frame_with_none_leaves_the_background_colour(self):
        self.assertEqual(
            self.three_frames(2, transparent=None, background=TEAL),
            picture([RED, TEAL, TEAL, RED, RED, RED, RED, BLUE]),
        )

    def test_the_background_colour_comes_from_the_colours_the_frame_used(self):
        # The frame's own table: entry 1 (GREEN's place) is green, entry 4 (TEAL's) is white.
        own = [(0, 0, 0), COLOURS[GREEN], (0, 0, 0), (0, 0, 0), COLOURS[WHITE], (0, 0, 0), (0, 0, 0), (0, 0, 0)]
        self.assertEqual(
            self.three_frames(2, transparent=None, own=own, background=TEAL),
            picture([RED, WHITE, WHITE, RED, RED, RED, RED, BLUE]),
        )

    def test_a_background_colour_past_the_frames_colours_is_black(self):
        own = [(0, 0, 0), COLOURS[GREEN]] + [(9, 9, 9)] * 6
        self.assertEqual(
            self.three_frames(2, transparent=None, own=own, background=8),
            picture([RED, BLACK, BLACK, RED, RED, RED, RED, BLUE]),
        )

    def test_a_pixel_past_the_frames_colours_is_black(self):
        import gifio

        def one_pixel(index, own=b""):
            # A 1x1 frame, LZW code size 4: clear (16), the index, end (17) as 5-bit codes.
            codes = 16 | index << 5 | 17 << 10
            flags = 0x80 if own else 0
            return (b"!\xf9\x04\x04\x0a\x00\x00\x00," + struct.pack("<HHHHB", 0, 0, 1, 1, flags) + own
                    + b"\x04\x02" + struct.pack("<H", codes) + b"\x00")

        red_green = bytes(COLOURS[RED] + COLOURS[GREEN])
        for name, shared, own in (("shared", red_green, b""), ("own", b"", red_green), ("none", b"", b"")):
            first = one_pixel(0, red_green)     # red, from a table of its own
            data = (b"GIF89a" + struct.pack("<HHBBB", 1, 1, 0x80 if shared else 0, 0, 0) + shared
                    + first + one_pixel(9, own) + b";")
            g = gifio.OnDiskGif(io.BytesIO(data))
            g.next_frame()
            self.assertEqual(g.bitmap, picture([RED]), name)
            g.next_frame()
            self.assertEqual(g.bitmap, picture([BLACK]), name)

    def test_disposal_previous_puts_back_what_the_frame_covered(self):
        for disposal in (3, 4, 7):
            self.assertEqual(self.three_frames(disposal), picture([RED, RED, RED, RED, RED, RED, RED, BLUE]), disposal)

    def test_a_frame_without_a_control_block_takes_nothing_from_the_one_before(self):
        g = self.open(
            frame(all_of(RED)),
            frame([GREEN, CLEAR], x=0, y=0, w=2, h=1, disposal=2, transparent=CLEAR),
            frame([CLEAR, BLUE], x=2, y=0, w=2, h=1, delay=None),
            frame([WHITE], x=0, y=1, w=1, h=1),
        )
        for _ in range(4):
            g.next_frame()
        # Its CLEAR is a colour, and it stays when the next frame is drawn.
        self.assertEqual(g.bitmap, picture([BLACK, BLACK, CLEAR, BLUE, WHITE, RED, RED, RED]))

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
        delays = [0.05, 0.1, 0.01, 0.3, 0.0]
        self.assertEqual([g.next_frame() for _ in range(5)], delays)
        # The totals are of those same numbers.
        self.assertEqual(g.min_delay, 0.0)
        self.assertEqual(g.max_delay, 0.3)
        self.assertAlmostEqual(g.duration, sum(delays))

    def test_the_shortest_delay_is_not_rounded_up(self):
        g = self.open(frame(all_of(RED), delay=1), frame(all_of(RED), delay=0))
        self.assertEqual((g.min_delay, g.max_delay), (0.01, 0.1))
        self.assertAlmostEqual(g.duration, 0.11)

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

    def refused(self, why, data):
        import gifio

        with self.assertRaises(ValueError) as raised:
            gifio.OnDiskGif(io.BytesIO(data))
        self.assertEqual(str(raised.exception), "gifio: " + why)

    def test_a_frame_past_the_canvas_edge_is_refused(self):
        self.refused("a frame reaches outside the canvas", gif(frame(all_of(RED)), frame([BLUE] * 6, x=3, y=1, w=3, h=2)))
        self.refused("a frame reaches outside the canvas", gif(frame([], w=0, h=2)))

    def test_what_a_broken_file_is_refused_for(self):
        whole = gif(frame(all_of(RED)))
        self.refused("not a GIF file", b"")
        self.refused("not a GIF file", b"GIF89a")
        self.refused("not a GIF file", b"PNG" + whole[3:])
        self.refused("the canvas has no size", gif(frame(all_of(RED)), width=0))
        self.refused("no frames", gif())
        self.refused("the file ends early", whole[:-5])
        self.refused("the file ends early", whole[:200])
        self.refused("unknown block", gif(b"?", frame(all_of(RED))))
        self.refused("unknown extension block", gif(b"!\x02\x00", frame(all_of(RED))))
        self.refused("bad graphic control extension", gif(b"!\xf9\x03\x00\x00\x00\x00", frame(all_of(RED))))
        self.refused("bad LZW code size", gif(frame(all_of(RED)).replace(b"\x00\x07\x09", b"\x00\x09\x09")))
        # A graphic control extension needs its frame.
        self.refused("the file ends early", gif(frame(all_of(RED)), b"!\xf9\x04\x00\x05\x00\x00\x00", end=b""))

    def test_a_canvas_too_large_is_refused_before_anything_is_allocated(self):
        # 46341 x 46341 is 2,147,488,281 pixels; the file is whole otherwise.
        self.refused(
            "the canvas is too large",
            b"GIF89a" + struct.pack("<HH", 46341, 46341) + b"\x80\x00\x00" + b"\x00\x00\x00\xff\xff\xff"
            + b"," + struct.pack("<HHHH", 0, 1, 1, 1) + b"\x00" + b"\x02\x02\x4c\x01\x00" + b";",
        )
        # 32768 x 32768 is one pixel past the most a canvas may have.
        self.refused("the canvas is too large", gif(frame([RED], w=1, h=1), width=32768, height=32768))

    def test_duration_stops_at_the_most_32_bits_hold(self):
        longest = frame([RED], w=1, h=1, delay=65535)
        g = self.open(*[longest] * 3276, width=1, height=1)
        self.assertAlmostEqual(g.duration, 3276 * 655.35)
        g = self.open(*[longest] * 3277, width=1, height=1)
        self.assertEqual(g.duration, 2147483.647)
        self.assertEqual((g.frame_count, g.min_delay, g.max_delay), (3277, 655.35, 655.35))

    def test_a_file_may_stop_after_a_whole_frame_and_carry_other_blocks(self):
        comment = b"!\xfe\x05hello\x00"
        text = b"!\x01\x02ab\x00"
        g = self.open(comment, frame(all_of(RED)), text, frame(all_of(BLUE)), end=b"")
        self.assertEqual(g.frame_count, 2)
        g.next_frame()
        g.next_frame()
        self.assertEqual(g.bitmap, picture(all_of(BLUE)))

    def test_after_a_damaged_frame_it_starts_over(self):
        damaged = frame([GREEN, GREEN, GREEN], x=0, y=0, w=4, h=1, delay=3)     # a pixel short
        g = self.open(frame([BLUE] * 4, x=0, y=1, w=4, h=1, delay=2), frame([RED], x=0, y=0, w=1, h=1), damaged)
        first = picture([BLACK] * 4 + [BLUE] * 4)
        for _ in range(2):
            self.assertEqual(g.next_frame(), 0.02)
            self.assertEqual(g.bitmap, first)
            g.next_frame()
            self.assertEqual(g.bitmap, picture([RED] + [BLACK] * 3 + [BLUE] * 4))
            with self.assertRaises(ValueError):
                g.next_frame()

    def test_a_resized_bitmap_is_refused(self):
        g = self.open(frame(all_of(RED)))
        g.bitmap.extend(b"..")
        with self.assertRaises(ValueError) as raised:
            g.next_frame()
        self.assertEqual(str(raised.exception), "gifio: bitmap was resized")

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
        kept = g.bitmap
        g.deinit()
        g.deinit()
        gone = "Object has been deinitialized and can no longer be used. Create a new object."
        for name in ("width", "height", "bitmap", "palette", "duration", "frame_count", "min_delay", "max_delay"):
            with self.assertRaises(ValueError, msg=name) as raised:
                getattr(g, name)
            self.assertEqual(str(raised.exception), gone)
        with self.assertRaises(ValueError) as raised:
            g.next_frame()
        self.assertEqual(str(raised.exception), gone)
        self.assertEqual(kept, picture(all_of(RED)))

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

    def test_a_canvas_too_large_is_refused(self):
        import gifio

        out = io.BytesIO()
        with self.assertRaises(ValueError) as raised:
            gifio.GifWriter(out, 46341, 46341, gifio.RGB565)
        self.assertEqual(str(raised.exception), "gifio: the canvas is too large")
        self.assertEqual(out.getvalue(), b"")
        # The size is checked after each side's range and before the colorspace.
        with self.assertRaises(ValueError) as raised:
            gifio.GifWriter(out, 65536, 65536, 99)
        self.assertEqual(str(raised.exception), "width and height must be 1..65535")
        with self.assertRaises(ValueError):
            gifio.GifWriter(out, 32768, 32768, 99)
        gifio.GifWriter(out, 32768, 32767, gifio.GS8).deinit()      # 1,073,709,056 pixels: allowed

    def test_the_colorspace_numbers(self):
        import gifio

        numbers = (gifio.RGB565, gifio.GS8, gifio.L8, gifio.RGB565_SWAPPED, gifio.BGR565, gifio.BGR565_SWAPPED)
        self.assertEqual(numbers, (1, 6, 6, 23, 24, 25))

    def test_bgr565_round_trip(self):
        import gifio

        # Blue in the top five bits: each colour comes back in its own channel.
        bgr = struct.pack("<6H", 0x001F, 0x07E0, 0xF800, 0xFFFF, 0x0000, 0xF81F)
        rgb = struct.pack("<6H", *self.EXACT)
        data = self.write(gifio.BGR565, [(bgr, None)])
        self.assertEqual(self.read(data), [(0.1, rgb)])
        swapped = self.write(gifio.BGR565_SWAPPED, [(struct.pack(">6H", *struct.unpack("<6H", bgr)), None)])
        self.assertEqual(swapped, data)
        # The same pixel bytes as RGB565, and only the colour table differs: red and blue change places.
        plain = self.write(gifio.RGB565, [(bgr, None)])
        self.assertEqual(data[:13] + data[13 + 384:], plain[:13] + plain[13 + 384:])
        self.assertEqual(data[13 + 3:13 + 6], bytes((85, 0, 0)))
        self.assertEqual(plain[13 + 3:13 + 6], bytes((0, 0, 85)))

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

    def test_a_delay_that_is_not_a_finite_number_is_refused(self):
        import gifio

        bitmap = bytes(self.W * self.H * 2)
        out = io.BytesIO()
        with gifio.GifWriter(out, self.W, self.H, gifio.RGB565) as writer:
            for delay, why in (
                (float("nan"), "delay must be non-negative"),
                (float("-inf"), "delay must be non-negative"),
                (float("inf"), "delay must be <= 655"),
            ):
                before = out.getvalue()
                with self.assertRaises(ValueError) as raised:
                    writer.add_frame(bitmap, delay)
                self.assertEqual(str(raised.exception), why)
                self.assertEqual(out.getvalue(), before)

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
