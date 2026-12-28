# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""`screen`: where a game draws, in the game's own coordinates."""

from . import text as _text
from .canvas import Bitmap, Canvas, _cost, _variants
from .colors import rgba
from .rect import Rect, _as_rect


def _images():
    from .art import images

    return images


class Surface:
    """A drawable canvas with the few ``pygame.Surface`` calls games reach for.

    ``screen.surface`` is one over the screen. ``Surface((w, h))`` makes an off-screen one.

    Args:
        size (tuple | Canvas): ``(w, h)`` for a new off-screen surface, or a canvas to wrap.
        alpha (bool): Give an off-screen surface a transparency of its own. It starts fully
            transparent, and each `fill`, `set_at` and `blit` makes what it covers opaque.

    Attributes:
        alpha (bytearray | None): One opacity byte a pixel for a surface made with ``alpha``.
    """

    def __init__(self, size, alpha=False):
        self.alpha = None
        if isinstance(size, Canvas):
            self.canvas = size
        else:
            self.canvas = Canvas(int(size[0]), int(size[1]))
            if alpha:
                self.alpha = bytearray(self.canvas.width * self.canvas.height)

    def mark(self, x, y, w, h, opacity=255):
        """Set the opacity of a rectangle of pixels, if this surface has transparency."""
        if self.alpha is None:
            return
        width = self.canvas.width
        x0 = max(0, int(x))
        y0 = max(0, int(y))
        x1 = min(width, int(x + w))
        y1 = min(self.canvas.height, int(y + h))
        if x1 <= x0:
            return
        row = bytes([opacity]) * (x1 - x0)
        for j in range(y0, y1):
            self.alpha[j * width + x0:j * width + x1] = row

    def _mark_bitmap(self, bm, x, y):
        """Add a bitmap's opacity over what is already there."""
        width = self.canvas.width
        for j in range(bm.h):
            py = y + j
            if not 0 <= py < self.canvas.height:
                continue
            for i in range(bm.w):
                px = x + i
                if not 0 <= px < width:
                    continue
                a = 255 if bm.alpha is None else bm.alpha[j * bm.w + i]
                if a:
                    old = self.alpha[py * width + px]
                    self.alpha[py * width + px] = a + old * (255 - a) // 255

    def get_width(self):
        return self.canvas.width

    def get_height(self):
        return self.canvas.height

    def get_size(self):
        return (self.canvas.width, self.canvas.height)

    def get_rect(self, **kwargs):
        rect = Rect(0, 0, self.canvas.width, self.canvas.height)
        for key, value in kwargs.items():
            setattr(rect, key, value)
        return rect

    def set_at(self, pos, color):
        """Set one pixel."""
        self.canvas.pixel(pos[0], pos[1], color)
        self.mark(pos[0], pos[1], 1, 1, rgba(color)[3])

    def get_at(self, pos):
        """Return the ``(r, g, b)`` of one pixel."""
        return self.canvas.get_pixel(pos[0], pos[1])

    def fill(self, color, rect=None):
        """Fill the whole surface, or just ``rect``; a colour with an alpha below 255 blends."""
        if rect is None:
            self.canvas.clear(color)
            self.mark(0, 0, self.canvas.width, self.canvas.height, rgba(color)[3])
            return
        x, y, w, h = _as_rect(rect)
        self.canvas.fill_rect(x, y, w, h, color)
        self.mark(x, y, w, h, rgba(color)[3])

    def blit(self, source, pos):
        """Draw a picture, another surface or a name from ``images`` with its top-left at ``pos``."""
        bm, x, y = _blit(self.canvas, source, pos)
        if self.alpha is not None:
            self._mark_bitmap(bm, x, y)


def _surface_bitmap(canvas, source):
    """Return a surface's pixels at the canvas's scale, reusing the last copy while they are unchanged.

    A surface can be drawn into at any time, so the cached copy keeps the pixels it was made from
    and is used only while they still match.
    """
    inner = source.canvas
    buf = inner.buf
    alpha = source.alpha
    key = (id(source), inner.screen_w, inner.screen_h, round(canvas.scale * 1000))
    found = _variants.get(key)
    if found is not None and found[0] == buf and found[1] == alpha:
        return found[2]
    pix = bytearray(buf)
    plane = None if alpha is None else bytearray(alpha)
    raw = Bitmap(inner.screen_w, inner.screen_h, pix, plane)
    bm = raw.scaled(inner.screen_w * canvas.scale, inner.screen_h * canvas.scale)
    cost = _cost(raw) + (0 if bm is raw else _cost(bm))
    # The shared cache enforces its byte limit, and a full-screen surface can use most of it.
    _variants.put(key, (pix, plane, bm), cost)
    return bm


def _bitmap_of(canvas, source):
    """Return ``(bitmap, logical_w, logical_h)`` for a name, `Art` or `Surface`."""
    if isinstance(source, Surface):
        inner = source.canvas
        return _surface_bitmap(canvas, source), inner.width, inner.height
    art = _images().get(source) if isinstance(source, str) else source
    return art.bitmap(canvas.scale), art.w, art.h


def _blit(canvas, source, pos):
    if not isinstance(pos, (tuple, list)):
        pos = (pos.x, pos.y)
    bm, _, _ = _bitmap_of(canvas, source)
    x = canvas.dx(pos[0])
    y = canvas.dy(pos[1])
    canvas.blit(bm, x, y)
    return bm, x, y


class ScreenDraw:
    """``screen.draw``: shapes and text."""

    def __init__(self, screen):
        self._screen = screen

    def line(self, start, end, color, width=1):
        """Draw a line."""
        self._screen.canvas.line(start[0], start[1], end[0], end[1], color, width)

    def rect(self, rect, color, width=1):
        """Draw the edge of a rectangle."""
        x, y, w, h = _as_rect(rect)
        self._screen.canvas.rect_outline(x, y, w, h, color, width)

    def filled_rect(self, rect, color):
        """Fill a rectangle."""
        x, y, w, h = _as_rect(rect)
        self._screen.canvas.fill_rect(x, y, w, h, color)

    def circle(self, pos, radius, color, width=1):
        """Draw the edge of a circle."""
        self._screen.canvas.circle(pos[0], pos[1], radius, color, width)

    def filled_circle(self, pos, radius, color):
        """Fill a circle."""
        self._screen.canvas.circle(pos[0], pos[1], radius, color, filled=True)

    def text(self, text, pos=None, **kwargs):
        """Draw text. See `gamekit.text.KEYWORDS` for the options.

        Example::

            screen.draw.text("Score 10", midtop=(400, 10), fontsize=40, color="orange",
                             shadow=(1, 1), scolor="black")
        """
        return _text.draw_text(self._screen.canvas, self._screen.base, text, pos, **kwargs)

    def textbox(self, text, rect, **kwargs):
        """Draw text at the largest size that fits a rectangle, centred in it."""
        screen = self._screen
        x, y, w, h = _as_rect(rect)
        size = _text.fit_fontsize(screen.canvas, screen.base, text, w, h, kwargs)
        opts = dict(kwargs)
        opts["fontsize"] = size
        opts.setdefault("align", "center")
        opts["center"] = (x + w / 2.0, y + h / 2.0)
        opts["width"] = w
        return _text.draw_text(screen.canvas, screen.base, text, None, **opts)


class Screen:
    """The game's screen. A game doesn't make one: it uses ``screen``.

    Attributes:
        canvas (Canvas | None): What is drawn into, set when a game starts.
        base (str): The game's folder, where ``fonts/`` is.
        draw (ScreenDraw): Shapes and text.
    """

    def __init__(self):
        self.canvas = None
        self.base = "."
        self.draw = ScreenDraw(self)

    @property
    def width(self):
        return self.canvas.width

    @property
    def height(self):
        return self.canvas.height

    @property
    def surface(self):
        """A `Surface` over the screen, for code that draws with ``pygame.draw``."""
        return Surface(self.canvas)

    def bounds(self):
        """Return the screen as a `Rect`."""
        return Rect(0, 0, self.canvas.width, self.canvas.height)

    def clear(self):
        """Fill the screen with black."""
        self.canvas.clear((0, 0, 0))

    def fill(self, color, gcolor=None):
        """Fill the screen with a colour, or with a top-to-bottom gradient when ``gcolor`` is given."""
        canvas = self.canvas
        if gcolor is None:
            canvas.clear(color)
            return
        top = rgba(color)
        bottom = rgba(gcolor)
        rows = canvas.out_h
        canvas.covered()
        for r in range(rows):
            c = tuple((top[i] * (rows - 1 - r) + bottom[i] * r) // max(1, rows - 1) for i in range(3))
            canvas.fb.fill_rect(canvas.ox, canvas.oy + r, canvas.out_w, 1, ((c[0] & 0xF8) << 8) | ((c[1] & 0xFC) << 3) | (c[2] >> 3))

    def blit(self, image, pos):
        """Draw a picture from ``images``, an `Art` or a surface with its top-left at ``pos``."""
        _blit(self.canvas, image, pos)


screen = Screen()
