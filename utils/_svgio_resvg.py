# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""svgio on CPython: SVG decode, the same API as MicroPython's built-in
svgio (omnipython-builds' modules/svgio), over resvg and Pillow.

    d = svgio.SvgDecoder()
    w, h = d.open("wifi.svg", width=48)          # or bytes, or a stream
    d.decode(pixels, alpha)                      # RGB565 and coverage
    d.decode(fb_buf, x=10, y=10, stride=480)     # blended over what's there
    d.decode(fb_buf, rows=(0, 120))              # a band of the picture
    d.open("ship.svg", width=48, angle=30)       # turned 30 degrees counter-clockwise, still sharp
    d.open(drawing)                              # or a drawing in the compact form
    d.decode(pixels, alpha, colors={0xFF0000: 0x00A0FF})    # in other colours

An app imports svgio and doesn't care which runtime it's on. Pixels are
native-order (little-endian) RGB565, as displaydev framebuffers hold them.
resvg reads more SVG than the MicroPython module does, so a file that draws
the same everywhere keeps to what that module reads: shapes, paths,
strokes, transforms, opacity and gradients, with text turned into paths.
"""

import base64
import io
import math
import re

from _svgio_colour import colour
from _svgio_compact import expand

try:
    import resvg_py
    from PIL import Image, ImageChops
except ImportError as e:  # pragma: no cover - the message is the point
    raise ImportError(
        "svgio needs resvg-py and Pillow on CPython. Install them with:  pip install resvg-py pillow"
    ) from e

_MAX = 32767


def _render(text, zoom):
    """The SVG drawn at zoom, as a Pillow RGBA image."""
    try:
        png = resvg_py.svg_to_bytes(svg_string=text, zoom=zoom, skip_system_fonts=True)
    except ValueError:
        raise ValueError("svgio: not an SVG with a size") from None
    return Image.open(io.BytesIO(png)).convert("RGBA")


def _turned_box(width, height, angle):
    """The box that holds a width by height picture turned angle degrees; a quarter turn swaps the sides exactly."""
    r = math.radians(angle)
    c, s = abs(math.cos(r)), abs(math.sin(r))
    if angle % 90 == 0:
        c, s = round(c), round(s)
    return int(math.ceil(width * c + height * s - 0.001)), int(math.ceil(width * s + height * c - 0.001))


def _turned(text, size, box, angle):
    """*text* as vectors, size drawn about the middle of box and turned angle degrees counter-clockwise.

    resvg draws the SVG as a nested image, so the turn is made on its
    outlines and an edge at 30 degrees is as sharp as one at 0.
    """
    (w, h), (bw, bh) = size, box
    data = base64.b64encode(text.encode("utf-8")).decode("ascii")
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
        'width="%d" height="%d" viewBox="0 0 %d %d">'
        '<g transform="translate(%r %r) rotate(%r) translate(%r %r)">'
        '<image width="%d" height="%d" preserveAspectRatio="none" '
        'xlink:href="data:image/svg+xml;base64,%s"/></g></svg>'
    ) % (bw, bh, bw, bh, bw / 2, bh / 2, -angle, -w / 2, -h / 2, w, h, data)


def _to_565(rgb):
    """A Pillow RGB image as native-order RGB565 bytes, truncating as the C module does."""
    r, g, b = rgb.split()
    # the two bytes of each pixel, built from disjoint bits so add() never clips
    hi = ImageChops.add(r.point(lambda v: v & 0xF8), g.point(lambda v: v >> 5))
    lo = ImageChops.add(g.point(lambda v: (v & 0x1C) << 3), b.point(lambda v: v >> 3))
    return Image.merge("LA", (lo, hi)).tobytes()


# A fill, a stroke or a gradient stop's colour, as an attribute and as a
# declaration in style="" or a <style> sheet.
_PAINT = re.compile(
    r"""(?<![\w-])(fill|stroke|stop-color)(\s*=\s*)(["'])(.*?)\3"""
    r"""|(?<![\w-])(fill|stroke|stop-color)(\s*:\s*)([^;"'}]+)"""
)


def _recolored(text, colors):
    """*text* with each fill, stroke and stop colour that is a key of *colors* written as its value.

    A colour is matched by what it is, however the SVG spells it: ``#rgb``,
    ``#rrggbb``, ``rgb()`` or one of the ten names MicroPython's svgio reads.
    Its opacity is a separate attribute and stays.
    """
    if not isinstance(colors, dict):
        raise TypeError("colors is a dict of 0xRRGGBB to 0xRRGGBB")
    if any(not 0 <= c <= 0xFFFFFF for pair in colors.items() for c in pair):
        raise ValueError("colors is a dict of 0xRRGGBB to 0xRRGGBB")

    def swap(m):
        value = m.group(4) if m.group(1) else m.group(7)
        rgb = colour(value)
        if rgb is None:
            return m.group(0)
        key = rgb[0] << 16 | rgb[1] << 8 | rgb[2]
        if key not in colors:
            return m.group(0)
        new = "#%06x" % colors[key]
        if m.group(1):
            return m.group(1) + m.group(2) + m.group(3) + new + m.group(3)
        return m.group(5) + m.group(6) + new

    return _PAINT.sub(swap, text) if colors else text


class Buffer(bytearray):
    """Bytes to draw pictures into.

    On a board these come from outside MicroPython's heap, where its
    collector doesn't read them. Here it is a ``bytearray`` with ``close()``.
    """

    def __init__(self, size):
        if size < 1:
            raise ValueError("svgio: a Buffer has at least one byte")
        super().__init__(size)

    def close(self):
        """Let the bytes go, unless a memoryview still shows them."""
        try:
            self.clear()
        except BufferError:
            pass


class SvgDecoder:
    """``SvgDecoder()``: ``open(source, width=)``, then ``decode(target, alpha)``."""

    def __init__(self, *, memory=None):
        # The firmware module works inside `memory` bytes of its own. Here
        # resvg has its own memory, so the argument is checked and kept.
        if memory is not None and memory < 4096:
            raise ValueError("svgio: memory must be at least 4096 bytes")
        self._memory = 0 if memory is None else memory & ~7
        self._text = None
        self._size = None
        self._zoom = 1.0
        self._turn = None

    @property
    def memory(self):
        return self._memory

    @property
    def memory_peak(self):
        """Always 0 here: the working memory is resvg's, not this decoder's."""
        return 0

    @property
    def width(self):
        if self._size is None:
            raise RuntimeError("width needs a successful open()")
        return self._size[0]

    @property
    def height(self):
        if self._size is None:
            raise RuntimeError("height needs a successful open()")
        return self._size[1]

    def close(self):
        """Let go of the SVG."""
        self._text = self._size = self._turn = None
        self._memory = 0

    def open(self, source, *, width=None, height=None, scale=None, angle=None):
        """``source``: bytes-like, a path, or a binary stream. Returns (width, height).

        ``angle`` turns the drawing that many degrees counter-clockwise,
        about its middle, as outlines. ``width``, ``height`` and ``scale``
        size it before the turn, and the size returned is the box that holds
        the turned drawing.
        """
        if sum(v is not None for v in (width, height, scale)) > 1:
            raise ValueError("give one of width, height and scale")
        if angle is not None:
            if not isinstance(angle, (int, float)) or isinstance(angle, bool):
                raise TypeError("angle is a number of degrees")
            if not math.isfinite(angle):
                raise ValueError("svgio: angle must be a finite number of degrees")
        self._text = self._size = self._turn = None
        if isinstance(source, str):
            with open(source, "rb") as f:
                data = f.read()
        elif hasattr(source, "read"):
            data = source.read()
        else:
            data = bytes(memoryview(source).cast("B"))
        if data[:4] == b"\x01SVG":
            data = expand(data)
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            raise ValueError("svgio: not an SVG with a size") from None
        own = _render(text, 1.0).size
        if width is not None:
            zoom = width / own[0]
        elif height is not None:
            zoom = height / own[1]
        else:
            zoom = 1.0 if scale is None else float(scale)
        w, h = int(own[0] * zoom + 0.5), int(own[1] * zoom + 0.5)
        if not (zoom > 0 and 1 <= w <= _MAX and 1 <= h <= _MAX):
            raise ValueError("svgio: the size must come to 1..32767 pixels a side")
        if angle is not None and angle % 360:
            bw, bh = _turned_box(w, h, angle)
            if not (1 <= bw <= _MAX and 1 <= bh <= _MAX):
                raise ValueError("svgio: the size must come to 1..32767 pixels a side")
            self._turn = ((w, h), float(angle))
            w, h = bw, bh
        self._text, self._size, self._zoom = text, (w, h), zoom
        return w, h

    def decode(self, target, alpha=None, *, x=0, y=0, stride=None, rows=None, colors=None):
        """RGB565 into ``target`` and coverage into ``alpha``; ``target`` alone blends.

        ``rows=(first, end)`` draws only those rows of the image, where they
        sit in the whole picture. ``colors={0xRRGGBB: 0xRRGGBB}`` draws it
        with those colours swapped: each fill, stroke and gradient stop that
        is one of the keys, however the SVG wrote it, keeping its opacity.
        """
        if self._text is None:
            raise RuntimeError("decode() without open(): it needs a successful open()")
        if target is None and alpha is None:
            raise ValueError("give a target, an alpha buffer, or both")
        w, h = self._size
        y0, y1 = 0, h
        if rows is not None:
            if len(rows) != 2 or not 0 <= rows[0] <= rows[1] <= h:
                raise ValueError("rows is (first, end) within the image's height")
            y0, y1 = rows
        stride = w if stride is None else stride
        if x < 0 or y < 0 or x + w > stride:
            raise ValueError("the image doesn't fit across the target at that x and stride")
        pix = memoryview(target).cast("B") if target is not None else None
        cov = memoryview(alpha).cast("B") if alpha is not None else None
        last = (y + y1 - 1) * stride + x + w if y1 > y0 else 0
        if pix is not None and pix.nbytes < last * 2:
            raise ValueError("target has %d bytes; it needs %d" % (pix.nbytes, last * 2))
        if cov is not None and cov.nbytes < last:
            raise ValueError("alpha has %d bytes; it needs %d" % (cov.nbytes, last))
        text = self._text if colors is None else _recolored(self._text, colors)
        if y1 == y0:
            return

        if self._turn is None:
            image = _render(text, self._zoom)
        else:
            unturned, angle = self._turn
            image = _render(_turned(text, unturned, self._size, angle), 1.0)
        if image.size != (w, h):
            # resvg rounds its canvas up; the C module rounds to nearest
            canvas = Image.new("RGBA", (w, h))
            canvas.paste(image.crop((0, 0, min(w, image.width), min(h, image.height))), (0, 0))
            image = canvas
        a = image.getchannel("A")
        rows = range(y0, y1)

        if cov is not None:
            mask = a.tobytes()
            for j in rows:
                at = (y + j) * stride + x
                cov[at : at + w] = mask[j * w : (j + 1) * w]
            if pix is not None:
                px = _to_565(image.convert("RGB"))
                for j in rows:
                    at = ((y + j) * stride + x) * 2
                    pix[at : at + w * 2] = px[j * w * 2 : (j + 1) * w * 2]
            return

        # Blended over what the target holds, widened to 8 bits a channel.
        under = b"".join(bytes(pix[((y + j) * stride + x) * 2 : ((y + j) * stride + x + w) * 2]) for j in rows)
        back = Image.frombuffer("RGB", (w, y1 - y0), under, "raw", "BGR;16", 0, 1)
        band = (0, y0, w, y1)
        px = _to_565(Image.composite(image.convert("RGB").crop(band), back, a.crop(band)))
        for j in rows:
            at = ((y + j) * stride + x) * 2
            pix[at : at + w * 2] = px[(j - y0) * w * 2 : (j - y0 + 1) * w * 2]
