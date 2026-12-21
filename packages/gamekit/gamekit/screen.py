# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""`screen`: where a game draws, in the game's own coordinates."""

from . import text as _text
from .canvas import Bitmap, Canvas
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
    """

    def __init__(self, size):
        if isinstance(size, Canvas):
            self.canvas = size
        else:
            self.canvas = Canvas(int(size[0]), int(size[1]))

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

    def get_at(self, pos):
        """Return the ``(r, g, b)`` of one pixel."""
        return self.canvas.get_pixel(pos[0], pos[1])

    def fill(self, color, rect=None):
        """Fill the whole surface, or just ``rect``; a colour with an alpha below 255 blends."""
        if rect is None:
            self.canvas.clear(color)
            return
        x, y, w, h = _as_rect(rect)
        self.canvas.fill_rect(x, y, w, h, color)

    def blit(self, source, pos):
        """Draw a picture, another surface or a name from ``images`` with its top-left at ``pos``."""
        _blit(self.canvas, source, pos)


def _bitmap_of(canvas, source):
    """Return ``(bitmap, logical_w, logical_h)`` for a name, `Art` or `Surface`."""
    if isinstance(source, Surface):
        inner = source.canvas
        raw = Bitmap(inner.screen_w, inner.screen_h, bytearray(inner.buf), None)
        return raw.scaled(inner.screen_w * canvas.scale, inner.screen_h * canvas.scale), inner.width, inner.height
    art = _images().get(source) if isinstance(source, str) else source
    return art.bitmap(canvas.scale), art.w, art.h


def _blit(canvas, source, pos):
    if not isinstance(pos, (tuple, list)):
        pos = (pos.x, pos.y)
    bm, _, _ = _bitmap_of(canvas, source)
    canvas.blit(bm, canvas.dx(pos[0]), canvas.dy(pos[1]))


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
        for r in range(rows):
            c = tuple((top[i] * (rows - 1 - r) + bottom[i] * r) // max(1, rows - 1) for i in range(3))
            canvas.fb.fill_rect(canvas.ox, canvas.oy + r, canvas.out_w, 1, ((c[0] & 0xF8) << 8) | ((c[1] & 0xFC) << 3) | (c[2] >> 3))

    def blit(self, image, pos):
        """Draw a picture from ``images``, an `Art` or a surface with its top-left at ``pos``."""
        _blit(self.canvas, image, pos)


screen = Screen()
