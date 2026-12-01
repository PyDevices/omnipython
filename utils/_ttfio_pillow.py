# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""ttfio under Pyodide: the same API as ttfio.py, with Pillow's FreeType drawing the glyphs.

Pyodide has no freetype-py, but its Pillow is built with FreeType. Pillow
draws each glyph's coverage; the font's own tables (head, hhea, hmtx, cmap),
read here, give the metrics, the advances and which characters it has, as
FreeType's face does for ttfio.py.
"""

import io
import struct

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError as e:  # pragma: no cover - the message is the point
    raise ImportError("ttfio needs Pillow on Pyodide: load Pyodide's pillow package first") from e


# How many times the size each glyph is drawn at before it's averaged down.
OVER = 4


def _round(v):
    """Half away from zero, as the C module rounds."""
    return -int(0.5 - v) if v < 0 else int(v + 0.5)


def _codepoint(ch):
    if isinstance(ch, int) and not isinstance(ch, bool):
        if not 0 <= ch <= 0x10FFFF:
            raise ValueError("codepoint out of range")
        return ch
    if isinstance(ch, str) and len(ch) == 1:
        return ord(ch)
    raise TypeError("expected one character or a codepoint")


def _px(px):
    v = float(px)
    if not 0 < v <= 1024:
        raise ValueError("px must be above 0 and at most 1024")
    return v


def _tables(data):
    """{tag: (offset, length)} of an sfnt font, or None if *data* isn't one."""
    if len(data) < 12 or data[:4] not in (b"\x00\x01\x00\x00", b"true", b"OTTO"):
        return None
    count = struct.unpack_from(">H", data, 4)[0]
    if len(data) < 12 + 16 * count:
        return None
    found = {}
    for i in range(count):
        tag, _, offset, length = struct.unpack_from(">4sIII", data, 12 + 16 * i)
        if offset + length > len(data):
            return None
        found[tag.decode("latin-1")] = (offset, length)
    return found


def _cmap(data, at):
    """The font's character map as {codepoint: glyph index}, from its best
    Unicode subtable (format 12, else format 4)."""
    count = struct.unpack_from(">H", data, at + 2)[0]
    best = None
    for i in range(count):
        platform, encoding, offset = struct.unpack_from(">HHI", data, at + 4 + 8 * i)
        fmt = struct.unpack_from(">H", data, at + offset)[0]
        if platform in (0, 3) and fmt in (4, 12) and (best is None or fmt > best[0]):
            best = (fmt, at + offset)
    found = {}
    if best is None:
        return found
    fmt, sub = best
    if fmt == 12:
        groups = struct.unpack_from(">I", data, sub + 12)[0]
        for i in range(groups):
            start, end, glyph = struct.unpack_from(">III", data, sub + 16 + 12 * i)
            for cp in range(start, end + 1):
                found[cp] = glyph + cp - start
        return found
    segs = struct.unpack_from(">H", data, sub + 6)[0] // 2
    ends = sub + 14
    starts = ends + 2 * segs + 2
    deltas = starts + 2 * segs
    ranges = deltas + 2 * segs
    for i in range(segs):
        end, start = struct.unpack_from(">H", data, ends + 2 * i)[0], struct.unpack_from(">H", data, starts + 2 * i)[0]
        delta = struct.unpack_from(">h", data, deltas + 2 * i)[0]
        offset = struct.unpack_from(">H", data, ranges + 2 * i)[0]
        for cp in range(start, end + 1):
            if cp == 0xFFFF:
                continue
            if offset == 0:
                glyph = (cp + delta) & 0xFFFF
            else:
                where = ranges + 2 * i + offset + 2 * (cp - start)
                glyph = struct.unpack_from(">H", data, where)[0]
                if glyph:
                    glyph = (glyph + delta) & 0xFFFF
            if glyph:
                found[cp] = glyph
    return found


class Font:
    """``Font(data, scratch=8192)``: a TrueType font from its bytes.

    ``scratch`` is checked as the C module checks it and otherwise unused:
    FreeType manages its own memory.
    """

    def __init__(self, data, scratch=8192):
        data = bytes(memoryview(data))
        if scratch < 256:
            raise ValueError("scratch must be at least 256 bytes")
        tables = _tables(data)
        if not tables or not all(t in tables for t in ("head", "hhea", "hmtx", "cmap")):
            raise ValueError("not a TrueType font")
        self._upem = struct.unpack_from(">H", data, tables["head"][0] + 18)[0]
        if not self._upem:
            raise ValueError("not a TrueType font")
        hhea = tables["hhea"][0]
        self._hhea = struct.unpack_from(">hhh", data, hhea + 4)
        self._long = struct.unpack_from(">H", data, hhea + 34)[0]
        self._hmtx = tables["hmtx"][0]
        self._map = _cmap(data, tables["cmap"][0])
        self._data = data
        self._sizes = {}
        self._drawn = {}
        try:
            self._face(12.0)
        except OSError:
            raise ValueError("not a TrueType font") from None

    @property
    def units_per_em(self):
        return self._upem

    def _face(self, px):
        face = self._sizes.get(px)
        if face is None:
            face = ImageFont.truetype(io.BytesIO(self._data), size=px, layout_engine=ImageFont.Layout.BASIC)
            self._sizes[px] = face
        return face

    def _advance(self, index):
        i = min(index, self._long - 1)
        return struct.unpack_from(">H", self._data, self._hmtx + 4 * i)[0]

    def _draw(self, cp, px):
        """The glyph's coverage and where it sits: (x, y, w, h, bytes), x and y
        from the pen position on the baseline.

        Pillow hints what it draws, and ttfio draws unhinted, so the glyph is
        drawn at OVER times the size and each OVER x OVER block averaged: that
        keeps an icon's box and ink within a few percent of a board's.
        """
        got = self._drawn.get((cp, px))
        if got is not None:
            return got
        face = self._face(px * OVER)
        x0, y0, x1, y1 = face.getbbox(chr(cp), anchor="ls")
        # Whole cells either side of the pen, so the cells fall on the 1x grid.
        left, top = max(0, -(x0 // OVER)), max(0, -(y0 // OVER))
        cols, rows = left + -(-x1 // OVER) + 1, top + -(-y1 // OVER) + 1
        img = Image.new("L", (cols * OVER, rows * OVER), 0)
        ImageDraw.Draw(img).text((left * OVER, top * OVER), chr(cp), font=face, fill=255, anchor="ls")
        img = img.reduce(OVER)
        ink = img.getbbox()
        if ink is None:
            got = (0, 0, 0, 0, b"")
        else:
            got = (ink[0] - left, ink[1] - top, ink[2] - ink[0], ink[3] - ink[1], img.crop(ink).tobytes())
        if len(self._drawn) > 512:
            self._drawn.clear()
        self._drawn[(cp, px)] = got
        return got

    def has(self, ch):
        return _codepoint(ch) in self._map

    def metrics(self, px):
        s = _px(px) / self._upem
        return tuple(_round(v * s) for v in self._hhea)

    def glyph(self, ch, px):
        cp = _codepoint(ch)
        index = self._map.get(cp)
        if not index:
            return None
        px = _px(px)
        x, y, w, h, _ = self._draw(cp, px)
        return (w, h, x, y, _round(self._advance(index) * px / self._upem))

    def render(self, ch, px, buf=None, *, stride=0):
        cp = _codepoint(ch)
        if cp not in self._map:
            raise KeyError("the font has no glyph for that character")
        _, _, w, h, src = self._draw(cp, _px(px))
        stride = stride or w
        if stride < w:
            raise ValueError("stride is narrower than the glyph")
        need = stride * (h - 1) + w if h else 0
        if buf is None:
            buf = bytearray(need)
        elif memoryview(buf).nbytes < need:
            raise ValueError("buf is too small for the glyph")
        out = memoryview(buf).cast("B")
        for row in range(h):
            out[row * stride:row * stride + w] = src[row * w:row * w + w]
        return buf
