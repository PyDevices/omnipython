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
narrowed from the GIF's colours by truncation. Pillow decodes each frame and
this module lays it over the last, so a pixel can differ from the firmware
module's only where the GIF leaves the choice open: what shows where no frame
has drawn, and what a frame restores to "background". Both are black here.
`GifWriter` writes the bytes CircuitPython's writer does: 128 fixed colours,
uncompressed.
"""

import io
import struct

try:
    from PIL import Image, ImageChops
except ImportError as e:  # pragma: no cover - the message is the point
    raise ImportError(
        "gifio needs Pillow on CPython. Install it with:  pip install pillow"
    ) from e

# GifWriter's colorspaces. RGB565 and GS8 are framebuf's numbers, and
# RGB565_SWAPPED is the firmware's own, above them, as pngio's RGB888 (16) is.
RGB565 = 1
GS8 = 6
L8 = GS8
RGB565_SWAPPED = 23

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

    def __init__(self, box, control, single):
        self.box = box
        flags, delay, transparent = control or (0, None, 0)
        self.delay = None if control is None else delay * 10    # ms; None: it sets none
        self.disposal = (flags >> 2) & 7
        self.transparent = transparent if flags & 1 else None
        self.single = single


def _blocks(data, at):
    """The offset past the run of sub-blocks at ``at``."""
    while data[at]:
        at += data[at] + 1
    return at + 1


def _table(data, at, flags):
    """A colour table's bytes, empty when ``flags`` says there's none."""
    if not flags & 0x80:
        return b""
    table = data[at:at + (6 << (flags & 7))]
    if len(table) < 6 << (flags & 7):
        raise IndexError
    return table


def _parse(data):
    """(width, height, frames) of a GIF's bytes."""
    if data[:6] not in (b"GIF87a", b"GIF89a") or len(data) < 13:
        raise ValueError("gifio: not a GIF")
    width, height, flags = struct.unpack_from("<HHB", data, 6)
    frames = []
    control = None
    try:
        shared = _table(data, 13, flags)
        at = 13 + len(shared)
        while data[at] != 0x3B:
            if data[at] == 0x21:
                if data[at + 1] == 0xF9 and data[at + 2] == 4:
                    control = struct.unpack_from("<BHB", data, at + 3)
                at = _blocks(data, at + 2)
            elif data[at] == 0x2C:
                x, y, w, h, local = struct.unpack_from("<HHHHB", data, at + 1)
                colours = _table(data, at + 10, local) or shared
                start = at + 10 + (len(colours) if local & 0x80 else 0)
                at = _blocks(data, start + 1)
                # The picture alone, as a GIF Pillow can decode: its colours,
                # then its pixels at 0, 0.
                size = max(len(colours) // 6, 1).bit_length() - 1
                single = (
                    b"GIF87a" + struct.pack("<HHBBB", w, h, 0x80 | size, 0, 0) + colours.ljust(6, b"\0")
                    + b"," + struct.pack("<HHHHB", 0, 0, w, h, local & 0x40) + data[start:at] + b";"
                )
                frames.append(_Frame((x, y, x + w, y + h), control, single))
                control = None
            else:
                raise IndexError
    except (IndexError, struct.error):
        raise ValueError("gifio: GIF image data is corrupt") from None
    if not frames or not width or not height:
        raise ValueError("gifio: GIF image data is corrupt")
    return width, height, frames


def _timing(frames):
    """(duration, min_delay, max_delay) of a GIF's frames, in seconds.

    Frames that set no delay aren't counted, and one under 20 ms counts as
    20 ms, as CircuitPython's reader counts them.
    """
    counted = [max(f.delay, 20) for f in frames if f.delay is not None]
    if not counted:
        return 0.0, 0.0, 0.0
    return sum(counted) / 1000, min(counted) / 1000, max(counted) / 1000


class OnDiskGif:
    """Play a GIF a frame at a time into one RGB565 buffer.

    ``bitmap`` is black until the first `next_frame`, which draws frame 0.
    Each call after that draws the next frame over it, with the GIF's
    transparency and disposal applied, and the frame after the last is frame 0
    on a black buffer again. A frame disposed "to background" leaves black.

    Args:
        file: The GIF's path, or a file open in binary mode. The whole file is
            read here, so it can be closed afterwards.

    Raises:
        TypeError: ``file`` is neither a path nor a binary file.
        ValueError: The file isn't a GIF, or it's cut short.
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
        self._timing = _timing(self._frames)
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
        """Release the frame buffer. Everything but `deinit` raises ValueError afterwards."""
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
        the `OnDiskGif`; `next_frame` redraws it in place."""
        return self._live()._bitmap

    @property
    def palette(self):
        """Always None: ``bitmap`` holds colours, not palette indexes."""
        self._live()
        return None

    @property
    def duration(self):
        """The length of one pass through the GIF, in seconds."""
        return self._live()._timing[0]

    @property
    def frame_count(self):
        """The number of frames in the GIF."""
        return len(self._live()._frames)

    @property
    def min_delay(self):
        """The shortest delay between frames, in seconds."""
        return self._live()._timing[1]

    @property
    def max_delay(self):
        """The longest delay between frames, in seconds."""
        return self._live()._timing[2]

    def next_frame(self):
        """Draw the next frame into ``bitmap``.

        Returns:
            The seconds to wait before the frame after it. A frame whose delay
            is zero says 0.1, and one that sets no delay says 0, as
            CircuitPython's reader does.

        Raises:
            ValueError: The frame's data is corrupt.
        """
        frame = self._live()._frames[self._next]
        try:
            picture = Image.open(io.BytesIO(frame.single))
            picture.load()
        except Exception:
            raise ValueError("gifio: GIF image data is corrupt") from None
        canvas, shown = self._canvas, self._shown
        if self._next == 0:
            canvas.paste((0, 0, 0), (0, 0) + canvas.size)
        elif shown.disposal == 2:
            canvas.paste((0, 0, 0), shown.box)
        elif shown.disposal == 3:
            canvas.paste(self._under, shown.box)
        self._under = canvas.crop(frame.box) if frame.disposal == 3 else None
        mask = None
        if frame.transparent is not None:
            mask = picture.point([0 if v == frame.transparent else 255 for v in range(256)], "1")
        canvas.paste(picture.convert("RGB"), frame.box, mask)
        self._bitmap[:] = _rgb565(canvas)
        self._shown = frame
        self._next = (self._next + 1) % len(self._frames)
        if frame.delay is None:
            return 0.0
        return frame.delay / 1000 if frame.delay else 0.1


# What GifWriter draws with: 2 bits of red, 3 of green and 2 of blue, or 128 greys.
_COLOURS = b"".join(
    bytes((((i >> 5) * 255 * 2 + 3) // 6, (((i >> 2) & 7) * 255 * 2 + 7) // 14, ((i & 3) * 255 * 2 + 3) // 6))
    for i in range(128)
)
_GREYS = b"".join(bytes(((i * 255 * 2 + 127) // 254,)) * 3 for i in range(128))

# Palette indexes from each byte of an RGB565 pixel, and from a grey.
_FROM_HIGH = bytes(((v >> 6) << 5) | ((v & 7) << 2) for v in range(256))
_FROM_LOW = bytes((v >> 3) & 3 for v in range(256))
_FROM_GREY = bytes(v >> 1 for v in range(256))

_RB_BAYER = ((0, 33, 8, 42), (50, 16, 58, 25), (12, 46, 4, 37), (63, 29, 54, 21))
_G_BAYER = ((0, 16, 4, 20), (24, 8, 28, 12), (6, 22, 2, 18), (31, 14, 26, 10))


def _dithered(low, high, width):
    """Palette indexes of RGB565 pixels with CircuitPython's ordered dither."""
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
        colorspace: What ``add_frame`` is given: ``RGB565`` (native order),
            ``RGB565_SWAPPED`` (high byte first) or ``L8`` (a grey byte a
            pixel; ``GS8`` is the same number).
        loop: Mark the GIF to play forever.
        dither: Dither colour frames with an ordered pattern.

    Raises:
        TypeError: ``colorspace`` isn't one of those, or ``file`` is neither a
            path nor a binary file.
    """

    def __init__(self, file, width, height, colorspace, loop=True, dither=False):
        self._file = None
        if colorspace not in (RGB565, RGB565_SWAPPED, L8):
            raise TypeError("unsupported colorspace for GifWriter")
        if not (1 <= width <= 65535 and 1 <= height <= 65535):
            raise ValueError("width and height must be 1..65535")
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
        header += _GREYS if colorspace == L8 else _COLOURS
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
            ValueError: ``delay`` is out of range, or the writer is deinitialized.
            IndexError: ``bitmap`` is too small.
        """
        if self._file is None:
            raise ValueError(_DEINITED)
        if not 0 <= delay <= 655:
            raise ValueError("delay must be 0..655")
        count = self._width * self._height
        data = memoryview(bitmap).cast("B")
        need = count if self._colorspace == L8 else count * 2
        if data.nbytes < need:
            raise IndexError("bitmap has %d bytes; %dx%d needs %d" % (data.nbytes, self._width, self._height, need))
        if self._colorspace == L8:
            indexes = bytes(data[:need]).translate(_FROM_GREY)
        else:
            low, high = bytes(data[0:need:2]), bytes(data[1:need:2])
            if self._colorspace == RGB565_SWAPPED:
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
