# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# Board code formats with %, as the other board libraries do.
# ruff: noqa: UP031

"""Text: fonts, wrapping, and the layers (shadow, outline, gradient) a game asks for."""

import math

import pygraphics

try:
    import ttfio
except ImportError:
    ttfio = None

from .canvas import _Cache
from .colors import rgb as _rgb
from .resources import exists, read_bytes

DEFAULT_SIZE = 24
# These units match ptext, which Pygame Zero's text drawing is built on.
OUTLINE_UNIT = 1 / 24
SHADOW_UNIT = 1 / 18


class BitmapFont:
    """The built-in 8x8 font with a narrower advance for Pygame Zero labels."""

    def __init__(self, px):
        # Pygame's default font has narrower letters than a square bitmap.
        # Keep all eight source rows and columns even for very small sizes.
        self.scale = max(1, round(px * 0.6 / 8))
        self.line_height = max(8, round(px * 0.6))
        self._advance = max(8, round(px * 0.375))

    def width(self, text):
        return len(text) * self._advance

    def line(self, text):
        """Return ``(mask, w, h)`` for one line."""
        w = max(1, self.width(text))
        h = self.line_height
        if not text:
            return bytearray(h), 1, h
        if w == len(text) * h and h == self.scale * 8:
            buf = bytearray(w * h)
            fb = pygraphics.FrameBuffer(buf, w, h, pygraphics.GS8, areas=False)
            fb.text8(text, 0, 0, 255, self.scale)
            return buf, w, h
        raw = bytearray(len(text) * 64)
        fb = pygraphics.FrameBuffer(raw, len(text) * 8, 8, pygraphics.GS8, areas=False)
        fb.text8(text, 0, 0, 255)
        stride = len(text) * 8
        if hasattr(pygraphics, "scale_buffer") and max(w, h) <= 32767:
            return pygraphics.scale_buffer(raw, stride, 8, w, h, 1), w, h
        buf = bytearray(w * h)
        for y in range(h):
            start = (y * 8 // h) * stride
            for x in range(w):
                buf[y * w + x] = raw[start + x * stride // w]
        return buf, w, h


class TTFont:
    """A TrueType font from a file, drawn at a pixel size through ttfio."""

    def __init__(self, data, px):
        if ttfio is None:
            raise ImportError("ttfio is needed to draw text in a font file")
        self.font = ttfio.Font(data)
        self.px = float(px)
        asc, desc, gap = self.font.metrics(self.px)
        self.ascent = asc
        self.line_height = max(1, asc - desc + gap)
        self._advance = {}

    def _adv(self, ch):
        got = self._advance.get(ch)
        if got is None:
            glyph = self.font.glyph(ch, self.px)
            got = glyph[4] if glyph else int(self.px / 2)
            self._advance[ch] = got
        return got

    def width(self, text):
        return sum(self._adv(ch) for ch in text)

    def line(self, text):
        w = max(1, self.width(text))
        h = self.line_height
        mask = bytearray(w * h)
        pen = 0
        for ch in text:
            glyph = self.font.glyph(ch, self.px)
            if glyph and glyph[0] and glyph[1]:
                gw, gh, gx, gy, _adv = glyph
                cover = self.font.render(ch, self.px)
                left = pen + gx
                top = self.ascent + gy
                for row in range(gh):
                    y = top + row
                    if not 0 <= y < h:
                        continue
                    x0 = max(0, left)
                    x1 = min(w, left + gw)
                    if x1 <= x0:
                        continue
                    src = cover[row * gw + (x0 - left):row * gw + (x1 - left)]
                    base = y * w
                    for i, v in enumerate(src):
                        at = base + x0 + i
                        mask[at] = max(mask[at], v)
            pen += self._adv(ch)
        return mask, w, h


_font_cache = {}


def get_font(base, name, px):
    """Return the font ``name`` (a path or ``fonts/<name>.ttf``) at ``px`` pixels; None means the built-in one."""
    px = max(1.0, float(px))
    key = (base, name, round(px, 2))
    font = _font_cache.get(key)
    if font is None:
        if name is None:
            font = BitmapFont(px)
        else:
            path = None
            for candidate in (name, base + "/fonts/" + name, base + "/fonts/" + name + ".ttf", name + ".ttf"):
                if exists(candidate):
                    path = candidate
                    break
            if path is None:
                raise OSError("No font found named %r in %s/fonts" % (name, base))
            font = TTFont(read_bytes(path), px)
        _font_cache[key] = font
    return font


def wrap(font, text, limit):
    """Split text on newlines, then break lines at spaces so none is wider than ``limit`` pixels."""
    lines = []
    for paragraph in text.split("\n"):
        if limit is None or font.width(paragraph) <= limit:
            lines.append(paragraph)
            continue
        current = ""
        for word in paragraph.split(" "):
            attempt = word if not current else current + " " + word
            if current and font.width(attempt) > limit:
                lines.append(current)
                current = word
            else:
                current = attempt
        lines.append(current)
    return lines


# Set text is kept so a score or a label that repeats from frame to frame is rasterized once. The
# mask doesn't hold a colour, so the same words in any colour share it. 256 KiB holds a few dozen
# lines of ordinary size, which is about as many different strings as a screen shows at once;
# a mask bigger than that is rebuilt on each draw.
_layouts = _Cache(256 * 1024, 32)
# The sizes a textbox settled on, which cost a few bytes each.
_fits = _Cache(8 * 1024, 64)


def _clear_caches():
    _font_cache.clear()
    _layouts.clear()
    _fits.clear()


def layout(font, text, limit, align, lineheight):
    """Set text into one coverage mask. Returns ``(mask, w, h)``, which the caller must not change."""
    key = (font, text, limit, align, lineheight)
    found = _layouts.get(key)
    if found is None:
        found = _set_text(font, text, limit, align, lineheight)
        _layouts.put(key, found, len(found[0]))
    return found


def _measure(font, text, limit, lineheight):
    """Return the ``(w, h)`` that `layout` would give, without drawing a pixel."""
    lines = wrap(font, text, limit)
    step = max(1, round(font.line_height * lineheight))
    return max(max(1, font.width(s)) for s in lines), step * (len(lines) - 1) + font.line_height


def _set_text(font, text, limit, align, lineheight):
    lines = wrap(font, text, limit)
    rendered = [font.line(s) for s in lines]
    step = max(1, round(font.line_height * lineheight))
    block_w = max(r[1] for r in rendered)
    block_h = step * (len(rendered) - 1) + max(r[2] for r in rendered)
    mask = bytearray(block_w * block_h)
    frac = {"left": 0.0, "center": 0.5, "right": 1.0}[align] if isinstance(align, str) else float(align)
    for index, (lmask, lw, lh) in enumerate(rendered):
        x0 = int((block_w - lw) * frac)
        for row in range(lh):
            at = (index * step + row) * block_w + x0
            piece = lmask[row * lw:(row + 1) * lw]
            # Lines may overlap when lineheight is below 1: keep the stronger coverage.
            have = mask[at:at + lw]
            if any(have):
                piece = bytes([max(b, a) for a, b in zip(have, piece)])
            mask[at:at + lw] = piece
    return mask, block_w, block_h


_ANCHORS = {
    "topleft": (0, 0), "midtop": (0.5, 0), "topright": (1, 0),
    "midleft": (0, 0.5), "center": (0.5, 0.5), "midright": (1, 0.5),
    "bottomleft": (0, 1), "midbottom": (0.5, 1), "bottomright": (1, 1),
}
_SINGLES = {"left": ("x", 0), "centerx": ("x", 0.5), "right": ("x", 1),
            "top": ("y", 0), "centery": ("y", 0.5), "bottom": ("y", 1)}
KEYWORDS = (
    tuple(_ANCHORS) + tuple(_SINGLES)
    + ("fontsize", "fontname", "color", "align", "alpha", "background", "lineheight",
       "shadow", "scolor", "owidth", "ocolor", "gcolor", "width")
)


def _resolve_anchor(pos, kwargs):
    """Find the point and fractions text hangs from: ``(x, y, fx, fy)``, logical units."""
    for name, (fx, fy) in _ANCHORS.items():
        if name in kwargs:
            value = kwargs[name]
            return value[0], value[1], fx, fy
    x = y = None
    fx = fy = 0.0
    for name, (axis, frac) in _SINGLES.items():
        if name in kwargs:
            if axis == "x":
                x, fx = kwargs[name], frac
            else:
                y, fy = kwargs[name], frac
    if pos is not None:
        if x is None:
            x = pos[0]
        if y is None:
            y = pos[1]
    return (x or 0), (y or 0), fx, fy


def draw_text(canvas, base, text, pos=None, **kwargs):
    """Draw text on a canvas the way Pygame Zero's ``screen.draw.text`` does.

    Args:
        canvas (Canvas): Where to draw.
        base (str): The game's folder, for ``fonts/``.
        text (str): What to say; ``\\n`` starts a new line.
        pos (tuple | None): Top-left of the text unless an anchor keyword says otherwise.
        **kwargs: Any of `KEYWORDS`.
    """
    unknown = [k for k in kwargs if k not in KEYWORDS]
    if unknown:
        raise TypeError("draw.text() got an unexpected keyword argument %r" % unknown[0])
    fontsize = kwargs.get("fontsize", DEFAULT_SIZE)
    px = fontsize * canvas.scale
    font = get_font(base, kwargs.get("fontname"), px)
    limit = None
    if kwargs.get("width") is not None:
        limit = int(kwargs["width"] * canvas.scale)
    mask, w, h = layout(font, text, limit, kwargs.get("align", "left"), kwargs.get("lineheight", 1.0))
    x, y, fx, fy = _resolve_anchor(pos, kwargs)
    left = canvas.dx(x) - round(w * fx)
    top = canvas.dy(y) - round(h * fy)
    opacity = round(max(0.0, min(1.0, kwargs.get("alpha", 1.0))) * 255)
    if kwargs.get("background") is not None:
        bg = _rgb(kwargs["background"])
        canvas.blend_mask(bytes([255]) * (w * h), w, h, left, top, bg, opacity)
    shadow = kwargs.get("shadow")
    if shadow is not None:
        sx = math.ceil(shadow[0] * fontsize * canvas.scale * SHADOW_UNIT)
        sy = math.ceil(shadow[1] * fontsize * canvas.scale * SHADOW_UNIT)
        canvas.blend_mask(mask, w, h, left + sx, top + sy, _rgb(kwargs.get("scolor", "black")), opacity)
    owidth = kwargs.get("owidth")
    if owidth:
        reach = max(1, math.ceil(owidth * fontsize * canvas.scale * OUTLINE_UNIT))
        ocolor = _rgb(kwargs.get("ocolor", "black"))
        for dy in range(-reach, reach + 1):
            for dx in range(-reach, reach + 1):
                if (dx or dy) and dx * dx + dy * dy <= reach * reach + 1:
                    canvas.blend_mask(mask, w, h, left + dx, top + dy, ocolor, opacity)
    top_color = _rgb(kwargs.get("color", "white"))
    gradient = kwargs.get("gcolor")
    if gradient is not None:
        bottom = _rgb(gradient)
        span = max(1, h - 1)
        colors = [
            tuple((top_color[i] * (span - r) + bottom[i] * r) // span for i in range(3))
            for r in range(h)
        ]
        canvas.blend_mask(mask, w, h, left, top, colors, opacity)
    else:
        canvas.blend_mask(mask, w, h, left, top, top_color, opacity)
    return (left, top, w, h)


def fit_fontsize(canvas, base, text, box_w, box_h, kwargs):
    """Return the largest font size whose wrapped text fits inside a box, in logical units."""
    lineheight = kwargs.get("lineheight", 1.0)
    key = (base, kwargs.get("fontname"), text, box_w, box_h, canvas.scale, lineheight)
    found = _fits.get(key)
    if found is not None:
        return found
    low, high = 1, 400
    while low < high:
        mid = (low + high + 1) // 2
        font = get_font(base, kwargs.get("fontname"), mid * canvas.scale)
        w, h = _measure(font, text, int(box_w * canvas.scale), lineheight)
        if w <= box_w * canvas.scale and h <= box_h * canvas.scale:
            low = mid
        else:
            high = mid - 1
    _fits.put(key, low, 64 + len(text))
    return low
