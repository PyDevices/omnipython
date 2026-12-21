# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""gifio on CPython: play and record animated GIFs, the same API as MicroPython's
built-in gifio (omnipython-builds' modules/gifio), over Pillow.

    with gifio.OnDiskGif("clip.gif") as gif:
        delay = gif.next_frame()            # gif.bitmap now holds the first frame
    with gifio.GifWriter("out.gif", 240, 135, gifio.RGB565) as writer:
        writer.add_frame(framebuffer, 0.1)

An app imports gifio and doesn't care which runtime it's on. `OnDiskGif.bitmap`
is native-order (little-endian) RGB565, as displaydev framebuffers hold them,
narrowed from the GIF's colours by truncation. Pillow decodes each frame's
pixels and this module lays them over the last by the firmware module's rules,
so every frame of a sound GIF is the firmware's, byte for byte, and so are the
delays. `GifWriter` writes the bytes the firmware's writer does: 128 fixed
colours, uncompressed.

Pixels can differ from the firmware's in one place: after `next_frame` raises
ValueError for a damaged frame, ``bitmap`` here still holds the frame before
it, where the firmware's holds whatever rows it decoded. Which damaged files
raise can differ too, since Pillow reads the pixel data here.

A pixel whose index is past its frame's colour table is black here. The
firmware gives black too, except in a frame with a local table, where it can
keep the colour an earlier frame's local table had at that index.
"""

import io
import struct

try:
    from PIL import Image, ImageChops
except ImportError as e:  # pragma: no cover - the message is the point
    raise ImportError(
        "gifio needs Pillow on CPython. Install it with:  pip install pillow"
    ) from e

# GifWriter's colorspaces, by the firmware's numbers: RGB565 and GS8 are
# framebuf's, and the rest come after the pixel formats its other modules share.
RGB565 = 1
GS8 = 6
L8 = GS8
RGB565_SWAPPED = 23
BGR565 = 24
BGR565_SWAPPED = 25

# The most pixels a canvas may have, so that a bitmap's size in bytes fits 32 bits.
_MAX_PIXELS = 0x3FFFFFFF
# Where `duration` stops, in milliseconds.
_MAX_DURATION = 0x7FFFFFFF

_DEINITED = "Object has been deinitialized and can no longer be used. Create a new object."


def _rgb565(image):
    """Native-order RGB565 bytes of a Pillow image."""
    r, g, b = image.convert("RGB").split()
    # The two bytes of each pixel, built from disjoint bits so add() never clips.
    hi = ImageChops.add(r.point(lambda v: v & 0xF8), g.point(lambda v: v >> 5))
    lo = ImageChops.add(g.point(lambda v: (v & 0x1C) << 3), b.point(lambda v: v >> 3))
    return Image.merge("LA", (lo, hi)).tobytes()


def _is_binary(file, method):
    return hasattr(file, method) and not isinstance(file, io.TextIOBase)


class _Frame:
    """One picture of a GIF: where it goes, how it's shown, and its own tiny GIF."""

    def __init__(self, box, control, fill, single):
        self.box = box
        flags, delay, transparent = control or (0, 0, 0)
        # Milliseconds to show it: none set is 0, and a delay of 0 plays as 100.
        self.delay = 0 if control is None else delay * 10 or 100
        self.disposal = (flags >> 2) & 7
        self.transparent = transparent if flags & 1 else None
        # What "dispose to background" leaves in its place.
        self.fill = (0, 0, 0) if flags & 1 else fill
        self.single = single


class _Bytes:
    """A GIF's bytes, read in order."""

    def __init__(self, data):
        self.data = data
        self.at = 0

    def take(self, count):
        """The next ``count`` bytes."""
        piece = self.data[self.at:self.at + count]
        if len(piece) < count:
            raise ValueError("gifio: the file ends early")
        self.at += count
        return piece

    def table(self, flags):
        """The colour table ``flags`` announces, empty when it announces none."""
        return self.take(6 << (flags & 7)) if flags & 0x80 else b""

    def skip_blocks(self, size):
        """Pass a run of sub-blocks whose first holds ``size`` bytes."""
        while size:
            size = self.take(size + 1)[-1]


def _parse(data):
    """(width, height, frames) of a GIF's bytes, checked as the firmware checks them."""
    if len(data) < 13 or data[:5] not in (b"GIF87", b"GIF89"):
        raise ValueError("gifio: not a GIF file")
    file = _Bytes(data)
    width, height, flags, background = struct.unpack_from("<HHBB", file.take(13), 6)
    if not width or not height:
        raise ValueError("gifio: the canvas has no size")
    if width * height > _MAX_PIXELS:
        raise ValueError("gifio: the canvas is too large")
    shared = file.table(flags)
    frames = []
    control = None
    while True:
        if file.at == len(data):
            if control is not None:     # a graphic control extension with no frame after it
                raise ValueError("gifio: the file ends early")
            break       # a file that stops after a whole frame
        kind = file.take(1)
        if kind == b";":
            break
        if kind == b"!":
            label, size = file.take(2)
            if label == 0xF9:
                if size != 4:
                    raise ValueError("gifio: bad graphic control extension")
                control = struct.unpack("<BHBx", file.take(5))
            elif label in (0xFF, 0xFE, 0x01):
                file.skip_blocks(size)
            else:
                raise ValueError("gifio: unknown extension block")
        elif kind == b",":
            x, y, w, h, local = struct.unpack("<HHHHB", file.take(9))
            if not w or not h or x + w > width or y + h > height:
                raise ValueError("gifio: a frame reaches outside the canvas")
            colours = file.table(local) or shared
            start = file.at
            code_size, size = file.take(2)
            if not 1 <= code_size <= 8:
                raise ValueError("gifio: bad LZW code size")
            file.skip_blocks(size)
            # The picture alone, as a GIF Pillow can decode: its colours padded
            # to 256 with black, so an index past the frame's table is black
            # whatever Pillow's version, then its pixels at 0, 0.
            single = (
                b"GIF87a" + struct.pack("<HHBBB", w, h, 0x87, 0, 0) + colours[:768].ljust(768, b"\0")
                + b"," + struct.pack("<HHHHB", 0, 0, w, h, local & 0x40) + data[start:file.at] + b";"
            )
            fill = tuple(colours[background * 3:background * 3 + 3].ljust(3, b"\0"))
            frames.append(_Frame((x, y, x + w, y + h), control, fill, single))
            control = None
        else:
            raise ValueError("gifio: unknown block")
    if not frames:
        raise ValueError("gifio: no frames")
    return width, height, frames


class OnDiskGif:
    """Play a GIF a frame at a time into one RGB565 buffer.

    ``bitmap`` is all zeros, black, until the first `next_frame`, which draws
    frame 0. Each call after that draws the next frame over it: transparent
    pixels keep what is underneath, and a frame that asks to be removed is
    removed before the next is drawn. The frame after the last is frame 0 on
    an empty bitmap again.

    A frame removed "to background" leaves black if it named a transparent
    colour, and otherwise the file's background colour, looked up in the
    colours that frame used. A frame removed "to previous" leaves what
    ``bitmap`` held just before it was drawn.

    Args:
        file: The GIF's path, or a file open in binary mode. The whole file is
            read here, so it can be closed afterwards.

    Raises:
        OSError: The file can't be opened or read.
        TypeError: The file is open in text mode.
        ValueError: The file isn't a GIF, is cut short or is corrupt, or its
            canvas has more than 1,073,741,823 pixels.
    """

    def __init__(self, file):
        self._bitmap = None
        if isinstance(file, str):
            with open(file, "rb") as f:
                data = f.read()
        elif _is_binary(file, "read"):
            file.seek(0)
            data = file.read()
        else:
            raise TypeError("file must be a file opened in byte mode")
        width, height, self._frames = _parse(data)
        delays = [f.delay for f in self._frames]
        self._timing = min(sum(delays), _MAX_DURATION) / 1000, min(delays) / 1000, max(delays) / 1000
        self._next = 0
        self._shown = None      # the frame in the bitmap, for its disposal
        self._under = None      # what that frame covered, if it wants it put back
        self._canvas = Image.new("RGB", (width, height))
        self._bitmap = bytearray(width * height * 2)

    def _live(self):
        if self._bitmap is None:
            raise ValueError(_DEINITED)
        return self

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.deinit()

    def deinit(self):
        """Let go of the GIF. Everything but `deinit` raises ValueError afterwards.

        A ``bitmap`` you kept still holds the last frame."""
        self._bitmap = None
        self._canvas = None
        self._frames = None

    @property
    def width(self):
        """The GIF's width in pixels."""
        return self._live()._canvas.size[0]

    @property
    def height(self):
        """The GIF's height in pixels."""
        return self._live()._canvas.size[1]

    @property
    def bitmap(self):
        """The current frame: a bytearray of ``width * height * 2`` bytes,
        native-order RGB565, row by row. It's the same object for the life of
        the `OnDiskGif`; `next_frame` redraws it in place. Don't resize it:
        `next_frame` raises ValueError if you have."""
        return self._live()._bitmap

    @property
    def palette(self):
        """Always None: ``bitmap`` holds colours, not palette indexes."""
        self._live()
        return None

    @property
    def duration(self):
        """Seconds for one pass: the sum of the delays `next_frame` returns.
        It stops at 2,147,483.647."""
        return self._live()._timing[0]

    @property
    def frame_count(self):
        """The number of frames in the GIF."""
        return len(self._live()._frames)

    @property
    def min_delay(self):
        """The shortest of the delays `next_frame` returns, in seconds."""
        return self._live()._timing[1]

    @property
    def max_delay(self):
        """The longest of the delays `next_frame` returns, in seconds."""
        return self._live()._timing[2]

    def next_frame(self):
        """Draw the next frame into ``bitmap``.

        Returns:
            The seconds to show it: the frame's delay, which the file holds in
            hundredths. A frame whose delay is 0 says 0.1, and a frame with no
            graphic control extension, the block that carries the delay, says 0.0.

        Raises:
            ValueError: The frame's data is corrupt, or ``bitmap`` was resized.
                The next call starts again from the first frame.
        """
        canvas = self._live()._canvas
        if len(self._bitmap) != canvas.size[0] * canvas.size[1] * 2:
            raise ValueError("gifio: bitmap was resized")
        frame = self._frames[self._next]
        # A failure below leaves this set, and the next call starts over.
        at, self._next = self._next, 0
        try:
            picture = Image.open(io.BytesIO(frame.single))
            picture.load()
        except Exception:
            raise ValueError("gifio: corrupt GIF data") from None
        shown = self._shown
        if at == 0:
            canvas.paste((0, 0, 0), (0, 0) + canvas.size)
        elif shown.disposal == 2:
            canvas.paste(shown.fill, shown.box)
        elif shown.disposal >= 3:
            canvas.paste(self._under, shown.box)
        self._under = canvas.crop(frame.box) if frame.disposal >= 3 else None
        mask = None
        if frame.transparent is not None:
            mask = picture.point([0 if v == frame.transparent else 255 for v in range(256)], "1")
        canvas.paste(picture.convert("RGB"), frame.box, mask)
        self._bitmap[:] = _rgb565(canvas)
        self._shown = frame
        self._next = (at + 1) % len(self._frames)
        return frame.delay / 1000


# What GifWriter draws with: 2 bits of red, 3 of green and 2 of blue, or 128 greys.
_COLOURS = b"".join(
    bytes((((i >> 5) * 255 * 2 + 3) // 6, (((i >> 2) & 7) * 255 * 2 + 7) // 14, ((i & 3) * 255 * 2 + 3) // 6))
    for i in range(128)
)
# The same with red and blue exchanged, for pixels that hold blue on top: the
# index is cut from a pixel the same way, and each colour lands in its channel.
_BGR_COLOURS = b"".join(_COLOURS[i:i + 3][::-1] for i in range(0, 384, 3))
_GREYS = b"".join(bytes(((i * 255 * 2 + 127) // 254,)) * 3 for i in range(128))

# Palette indexes from each byte of an RGB565 pixel, and from a grey.
_FROM_HIGH = bytes(((v >> 6) << 5) | ((v & 7) << 2) for v in range(256))
_FROM_LOW = bytes((v >> 3) & 3 for v in range(256))
_FROM_GREY = bytes(v >> 1 for v in range(256))

_RB_BAYER = ((0, 33, 8, 42), (50, 16, 58, 25), (12, 46, 4, 37), (63, 29, 54, 21))
_G_BAYER = ((0, 16, 4, 20), (24, 8, 28, 12), (6, 22, 2, 18), (31, 14, 26, 10))


def _dithered(low, high, width):
    """Palette indexes of 16-bit pixels with CircuitPython's ordered dither."""
    out = bytearray(len(low))
    x = y = 0
    for i in range(len(low)):
        pixel = high[i] << 8 | low[i]
        red = max(0, ((pixel >> 8) & 0xF8) - _RB_BAYER[x % 4][y % 4])
        green = max(0, ((pixel >> 3) & 0xFC) - _G_BAYER[x % 4][(y + 2) % 4])
        blue = max(0, ((pixel << 3) & 0xF8) - _RB_BAYER[(x + 2) % 4][y % 4])
        out[i] = ((red >> 1) & 0x60) | ((green >> 3) & 0x1C) | (blue >> 6)
        x += 1
        if x == width:
            x = 0
            y += 1
    return bytes(out)


class GifWriter:
    """Record frames to a GIF file.

    Args:
        file: A path to write, or a file open in binary mode.
        width: The width of every frame, in pixels.
        height: The height of every frame, in pixels.
        colorspace: What ``add_frame`` is given: ``RGB565`` or ``BGR565``
            (16 bits in native order, with red or blue in the top five),
            ``RGB565_SWAPPED`` or ``BGR565_SWAPPED`` (the same with their two
            bytes exchanged), or ``GS8`` (a grey byte a pixel; ``L8`` is the
            same number).
        loop: Mark the GIF to play forever.
        dither: Dither colour frames with an ordered pattern.

    Raises:
        OSError: The file can't be created or written.
        TypeError: ``colorspace`` isn't one of those, or ``file`` is open in
            text mode.
        ValueError: ``width`` or ``height`` isn't 1 to 65535, or ``width *
            height`` is more than 1,073,741,823 pixels.
    """

    def __init__(self, file, width, height, colorspace, loop=True, dither=False):
        self._file = None
        if not (1 <= width <= 65535 and 1 <= height <= 65535):
            raise ValueError("width and height must be 1..65535")
        if width * height > _MAX_PIXELS:
            raise ValueError("gifio: the canvas is too large")
        if colorspace not in (RGB565, RGB565_SWAPPED, BGR565, BGR565_SWAPPED, GS8):
            raise TypeError("unsupported colorspace for GifWriter")
        self._own_file = isinstance(file, str)
        if self._own_file:
            file = open(file, "wb")
        elif not _is_binary(file, "write"):
            raise TypeError("file must be a file opened in byte mode")
        self._width = width
        self._height = height
        self._colorspace = colorspace
        self._dither = dither
        header = b"GIF89a" + struct.pack("<HH", width, height) + b"\xf6\x00\x00"
        if colorspace == GS8:
            header += _GREYS
        else:
            header += _BGR_COLOURS if colorspace in (BGR565, BGR565_SWAPPED) else _COLOURS
        if loop:
            header += b"!\xff\x0bNETSCAPE2.0\x03\x01\x00\x00\x00"
        file.write(header)
        self._file = file

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.deinit()

    def __del__(self):
        try:
            self.deinit()
        except Exception:
            pass

    def deinit(self):
        """End the GIF. Closes the file if `GifWriter` opened it, and flushes it otherwise."""
        file, self._file = self._file, None
        if file is None:
            return
        file.write(b";")
        if self._own_file:
            file.close()
        else:
            file.flush()

    def add_frame(self, bitmap, delay=0.1):
        """Add a frame to the GIF.

        Args:
            bitmap: A buffer of ``width * height`` pixels in the writer's
                colorspace, row by row.
            delay: Seconds to show the frame, to the nearest 1/100, 655 at most.

        Raises:
            ValueError: ``delay`` is out of range or not a number (nan), or the
                writer is deinitialized.
            IndexError: ``bitmap`` is too small.
        """
        if self._file is None:
            raise ValueError(_DEINITED)
        # Written this way round so that nan, which compares false, is refused.
        if not delay >= 0:
            raise ValueError("delay must be non-negative")
        if delay > 655:
            raise ValueError("delay must be <= 655")
        count = self._width * self._height
        data = memoryview(bitmap).cast("B")
        need = count if self._colorspace == GS8 else count * 2
        if data.nbytes < need:
            raise IndexError("bitmap is smaller than width * height pixels")
        if self._colorspace == GS8:
            indexes = bytes(data[:need]).translate(_FROM_GREY)
        else:
            low, high = bytes(data[0:need:2]), bytes(data[1:need:2])
            if self._colorspace in (RGB565_SWAPPED, BGR565_SWAPPED):
                low, high = high, low
            if self._dither:
                indexes = _dithered(low, high, self._width)
            else:
                both = int.from_bytes(high.translate(_FROM_HIGH), "big") | int.from_bytes(low.translate(_FROM_LOW), "big")
                indexes = both.to_bytes(count, "big")
        out = bytearray()
        hundredths = int(delay * 100 + 0.5)
        if hundredths:
            out += b"!\xf9\x04\x04" + struct.pack("<H", hundredths) + b"\x00\x00"
        out += b"," + struct.pack("<HHHH", 0, 0, self._width, self._height) + b"\x00\x07"
        # Uncompressed: each block is a clear code, then up to 126 seven-bit
        # pixels as eight-bit codes, so the code size never grows.
        for at in range(0, count, 126):
            block = indexes[at:at + 126]
            out += bytes((len(block) + 1, 0x80)) + block
        out += b"\x01\x81\x00"
        self._file.write(out)
