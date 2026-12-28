# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# Board code formats with %, as the other board libraries do.
# ruff: noqa: UP031
"""Offer the few `pygame` calls that Pygame Zero games reach for, drawn by gamekit."""

import math as _math
import sys as _sys

from gamekit.canvas import Bitmap
from gamekit.colors import rgba
from gamekit.rect import Rect
from gamekit.screen import Surface as _Surface
from gamekit.screen import screen as _screen

__version__ = "2.0.0-gamekit"


class _Mixer:
    """The `pygame.mixer` calls games make before gamekit's own mixer exists."""

    def init(self, *args, **kwargs):
        return None

    def quit(self):
        return None

    def set_num_channels(self, count):
        return None


mixer = _Mixer()


class Color:
    """An `(r, g, b, a)` colour that also reads as a tuple."""

    def __init__(self, *args):
        if len(args) == 1:
            self.r, self.g, self.b, self.a = rgba(args[0])
        else:
            self.r, self.g, self.b, self.a = rgba(tuple(args))

    def __iter__(self):
        return iter((self.r, self.g, self.b, self.a))

    def __len__(self):
        return 4

    def __getitem__(self, index):
        return (self.r, self.g, self.b, self.a)[index]

    def __eq__(self, other):
        return tuple(self) == tuple(rgba(other)) if not isinstance(other, Color) else tuple(self) == tuple(other)

    def __repr__(self):
        return "Color(%d, %d, %d, %d)" % (self.r, self.g, self.b, self.a)


class Vector2:
    """A two-dimensional vector with the arithmetic games use."""

    def __init__(self, x=0.0, y=None):
        if y is None:
            if isinstance(x, (tuple, list, Vector2)):
                x, y = x[0], x[1]
            else:
                y = 0.0
        self.x = float(x)
        self.y = float(y)

    def __repr__(self):
        return "<Vector2(%s, %s)>" % (self.x, self.y)

    def __iter__(self):
        return iter((self.x, self.y))

    def __len__(self):
        return 2

    def __getitem__(self, index):
        return (self.x, self.y)[index]

    def __eq__(self, other):
        try:
            return self.x == other[0] and self.y == other[1]
        except (TypeError, IndexError):
            return False

    def __neg__(self):
        return Vector2(-self.x, -self.y)

    def __add__(self, other):
        return Vector2(self.x + other[0], self.y + other[1])

    __radd__ = __add__

    def __sub__(self, other):
        return Vector2(self.x - other[0], self.y - other[1])

    def __rsub__(self, other):
        return Vector2(other[0] - self.x, other[1] - self.y)

    def __mul__(self, k):
        if isinstance(k, (int, float)):
            return Vector2(self.x * k, self.y * k)
        return self.x * k[0] + self.y * k[1]

    def __rmul__(self, k):
        return self.__mul__(k)

    def __truediv__(self, k):
        return Vector2(self.x / k, self.y / k)

    def __setitem__(self, index, value):
        if index == 0:
            self.x = float(value)
        elif index == 1:
            self.y = float(value)
        else:
            raise IndexError("Vector2 index out of range")

    def __abs__(self):
        return self.length()

    def __bool__(self):
        return self.x != 0 or self.y != 0

    def __floordiv__(self, k):
        return Vector2(self.x // k, self.y // k)

    def __iadd__(self, other):
        self.x += other[0]
        self.y += other[1]
        return self

    def __isub__(self, other):
        self.x -= other[0]
        self.y -= other[1]
        return self

    def __imul__(self, k):
        self.x *= k
        self.y *= k
        return self

    def __itruediv__(self, k):
        self.x /= k
        self.y /= k
        return self

    def copy(self):
        return Vector2(self.x, self.y)

    def update(self, x=0.0, y=None):
        other = Vector2(x, y)
        self.x = other.x
        self.y = other.y

    def dot(self, other):
        return self.x * other[0] + self.y * other[1]

    def cross(self, other):
        return self.x * other[1] - self.y * other[0]

    def length(self):
        return _math.sqrt(self.x * self.x + self.y * self.y)

    magnitude = length

    def length_squared(self):
        return self.x * self.x + self.y * self.y

    magnitude_squared = length_squared

    def normalize(self):
        n = self.length()
        if n == 0:
            raise ValueError("Can't normalize Vector of length Zero")
        return Vector2(self.x / n, self.y / n)

    def normalize_ip(self):
        other = self.normalize()
        self.x = other.x
        self.y = other.y

    def scale_to_length(self, length):
        n = self.length()
        if n == 0:
            raise ValueError("Cannot scale a vector with zero length")
        self.x = self.x / n * length
        self.y = self.y / n * length

    def distance_to(self, other):
        return Vector2(self.x - other[0], self.y - other[1]).length()

    def distance_squared_to(self, other):
        return Vector2(self.x - other[0], self.y - other[1]).length_squared()

    def rotate(self, degrees):
        a = _math.radians(degrees)
        c = _math.cos(a)
        s = _math.sin(a)
        return Vector2(self.x * c - self.y * s, self.x * s + self.y * c)

    def rotate_ip(self, degrees):
        other = self.rotate(degrees)
        self.x = other.x
        self.y = other.y

    def angle_to(self, other):
        """Degrees to turn this vector to point the way ``other`` does."""
        return _math.degrees(_math.atan2(other[1], other[0]) - _math.atan2(self.y, self.x))

    def as_polar(self):
        """Return ``(length, degrees)``."""
        return (self.length(), _math.degrees(_math.atan2(self.y, self.x)))

    def from_polar(self, polar):
        """Set this vector from ``(length, degrees)``."""
        r, degrees = polar
        a = _math.radians(degrees)
        self.x = r * _math.cos(a)
        self.y = r * _math.sin(a)

    def lerp(self, other, t):
        return Vector2(self.x + (other[0] - self.x) * t, self.y + (other[1] - self.y) * t)

    def reflect(self, normal):
        n = Vector2(normal).normalize()
        d = 2 * self.dot(n)
        return Vector2(self.x - d * n.x, self.y - d * n.y)


def _submodule(name, **members):
    """Make ``pygame.<name>`` importable, as ``from pygame.math import Vector2`` needs."""
    try:
        module = type(_sys)("pygame." + name)
    except TypeError:  # MicroPython cannot build a module by calling its type

        class module:
            pass

    for key, value in members.items():
        setattr(module, key, value)
    _sys.modules["pygame." + name] = module
    return module


math = _submodule("math", Vector2=Vector2)
rect = _submodule("rect", Rect=Rect)
constants = _submodule(
    "constants", SRCALPHA=0x00010000, HWSURFACE=0x00000001, DOUBLEBUF=0x40000000, FULLSCREEN=0x80000000,
    RESIZABLE=0x00000010, HWACCEL=0x00000100, OPENGL=0x00000002, NOFRAME=0x00000020, SCALED=0x00000200,
)
SRCALPHA = constants.SRCALPHA
HWSURFACE = constants.HWSURFACE
DOUBLEBUF = constants.DOUBLEBUF
FULLSCREEN = constants.FULLSCREEN


class Surface(_Surface):
    """An off-screen picture you can draw on and `blit` to the screen.

    ``SRCALPHA`` in the flags gives it a transparency of its own: it starts clear, and what you
    draw on it, or `blit` onto it, becomes opaque. Other flags are accepted and ignored.
    """

    def __init__(self, size, flags=0, *args, **kwargs):
        flags = flags if isinstance(flags, int) else 0
        _Surface.__init__(self, (int(size[0]), int(size[1])), bool(flags & SRCALPHA))


def _target(surface):
    """Return the gamekit canvas behind a surface, `screen`, or `screen.surface`."""
    if surface is None or surface is _screen:
        return _screen.canvas
    return surface.canvas


def _mark(surface, x, y, w, h):
    """Make a rectangle of an alpha surface opaque, after drawing on it."""
    if surface is not None and surface is not _screen:
        surface.mark(x, y, w, h)


def _mark_line(surface, start, end, width):
    """Make the pixels a line covers on an alpha surface opaque."""
    if surface is None or surface is _screen or getattr(surface, "alpha", None) is None:
        return
    width = max(1, int(width))
    steps = max(abs(end[0] - start[0]), abs(end[1] - start[1]), 1)
    for i in range(int(steps) + 1):
        x = start[0] + (end[0] - start[0]) * i / steps
        y = start[1] + (end[1] - start[1]) * i / steps
        surface.mark(x - width // 2, y - width // 2, width, width)


class _Draw:
    """`pygame.draw`: lines and rectangles."""

    def line(self, surface, color, start, end, width=1):
        canvas = _target(surface)
        canvas.line(start[0], start[1], end[0], end[1], rgba(color), width)
        _mark_line(surface, start, end, width)
        return Rect(min(start[0], end[0]), min(start[1], end[1]), abs(end[0] - start[0]), abs(end[1] - start[1]))

    def rect(self, surface, color, rect, width=0):
        canvas = _target(surface)
        rect = Rect(rect)
        if width == 0:
            canvas.fill_rect(rect.x, rect.y, rect.width, rect.height, rgba(color))
            _mark(surface, rect.x, rect.y, rect.width, rect.height)
        else:
            canvas.rect_outline(rect.x, rect.y, rect.width, rect.height, rgba(color), width)
            _mark(surface, rect.x, rect.y, rect.width, width)
            _mark(surface, rect.x, rect.y + rect.height - width, rect.width, width)
            _mark(surface, rect.x, rect.y, width, rect.height)
            _mark(surface, rect.x + rect.width - width, rect.y, width, rect.height)
        return rect


draw = _Draw()
_sys.modules["pygame.draw"] = draw


def _as_surface(bitmap):
    """Make a `Surface` of a `Bitmap`, keeping the bitmap's transparency."""
    out = Surface((bitmap.w, bitmap.h), SRCALPHA if bitmap.alpha is not None else 0)
    out.canvas.buf[:] = bitmap.pix
    if bitmap.alpha is not None:
        out.alpha[:] = bitmap.alpha
    return out


def _bitmap_from(surface):
    """Return a `Bitmap` of a surface, or of a picture from ``images`` at its own size."""
    if not hasattr(surface, "canvas"):
        return surface.bitmap(1)
    inner = surface.canvas
    alpha = None if surface.alpha is None else bytearray(surface.alpha)
    return Bitmap(inner.width, inner.height, bytearray(inner.buf), alpha)


class _Transform:
    """`pygame.transform`: flip, rotate and scale a surface into a new one."""

    def flip(self, surface, xbool, ybool):
        return _as_surface(_bitmap_from(surface).flipped(bool(xbool), bool(ybool)))

    def rotate(self, surface, angle):
        return _as_surface(_bitmap_from(surface).rotated(angle))

    def scale(self, surface, size, dest_surface=None):
        """Scale a surface to ``size``, into a new one or into ``dest_surface``.

        On the screen, ``size`` is in the game's own units: it is drawn at the screen's scale,
        so a game that fills its 800 by 800 canvas still fills it on a smaller panel.
        """
        if dest_surface is None:
            return _as_surface(_bitmap_from(surface).scaled(int(size[0]), int(size[1])))
        canvas = _target(dest_surface)
        left, top, width, height = canvas.device_rect(0, 0, int(size[0]), int(size[1]))
        # Scaling into another canvas ends before the source can change, so it needn't be copied.
        inner = getattr(surface, "canvas", None)
        if inner is not None and inner is not canvas and inner.buf is not canvas.buf:
            source = Bitmap(inner.width, inner.height, inner.buf, surface.alpha)
        else:
            source = _bitmap_from(surface)
        if source.alpha is None and (left, top, width, height) == (canvas.ox, canvas.oy, canvas.out_w, canvas.out_h):
            canvas.covered()  # nothing of the last picture survives, so it needn't be copied first
        if width * source.h == height * source.w and canvas.blit_turned(source, left + width // 2, top + height // 2, width / source.w, 0):
            return dest_surface  # pygraphics scaled it, by nearest pixel, much faster than a Python loop
        scaled = source.scaled(width, height)
        if scaled is source and inner is not None:
            scaled = _bitmap_from(surface)  # blit may queue it, so it can't be the live buffer
        canvas.blit(scaled, left, top)
        return dest_surface


transform = _Transform()
_sys.modules["pygame.transform"] = transform


def init():
    return (0, 0)


def quit():
    return None
