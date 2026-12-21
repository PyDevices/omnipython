# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# Board code formats with %, as the other board libraries do.
# ruff: noqa: UP031

"""Rectangles with the names a Pygame Zero game uses."""



def _as_rect(obj):
    """Return ``(x, y, w, h)`` for a rect, an actor or a 4-tuple."""
    inner = getattr(obj, "_rect", None)
    if inner is not None:
        obj = inner
    if isinstance(obj, Rect):
        return obj.x, obj.y, obj.w, obj.h
    if len(obj) == 2:
        return obj[0][0], obj[0][1], obj[1][0], obj[1][1]
    return obj[0], obj[1], obj[2], obj[3]


class Rect:
    """An integer rectangle: ``Rect(x, y, w, h)``, ``Rect((x, y), (w, h))`` or ``Rect(rect)``.

    Every position and size name from pygame's ``Rect`` is a property you can read
    and assign, and assigning moves the rectangle without resizing it, except
    ``w``, ``h``, ``width``, ``height`` and ``size``.

    Example::

        r = Rect(10, 20, 30, 40)
        r.center = (100, 100)
        print(r.topleft)  # (85, 80)
    """

    _cast = staticmethod(int)

    def __init__(self, *args):
        if len(args) == 1:
            args = _as_rect(args[0])
        elif len(args) == 2:
            args = (args[0][0], args[0][1], args[1][0], args[1][1])
        if len(args) != 4:
            raise TypeError("Rect needs x, y, w, h")
        cast = self._cast
        self.x = cast(args[0])
        self.y = cast(args[1])
        self.w = cast(args[2])
        self.h = cast(args[3])

    def __repr__(self):
        return "%s(%s, %s, %s, %s)" % (type(self).__name__, self.x, self.y, self.w, self.h)

    def __eq__(self, other):
        try:
            return _as_rect(other) == (self.x, self.y, self.w, self.h)
        except (TypeError, IndexError):
            return False

    def __ne__(self, other):
        return not self == other

    def __hash__(self):
        return hash((self.x, self.y, self.w, self.h))

    def __iter__(self):
        return iter((self.x, self.y, self.w, self.h))

    def __len__(self):
        return 4

    def __getitem__(self, index):
        return (self.x, self.y, self.w, self.h)[index]

    def __bool__(self):
        return self.w != 0 and self.h != 0

    def copy(self):
        """Return a new rectangle with the same position and size."""
        return type(self)(self.x, self.y, self.w, self.h)

    # -- names --------------------------------------------------------------

    @property
    def width(self):
        return self.w

    @width.setter
    def width(self, value):
        self.w = self._cast(value)

    @property
    def height(self):
        return self.h

    @height.setter
    def height(self, value):
        self.h = self._cast(value)

    @property
    def size(self):
        return (self.w, self.h)

    @size.setter
    def size(self, value):
        self.w = self._cast(value[0])
        self.h = self._cast(value[1])

    @property
    def left(self):
        return self.x

    @left.setter
    def left(self, value):
        self.x = self._cast(value)

    @property
    def top(self):
        return self.y

    @top.setter
    def top(self, value):
        self.y = self._cast(value)

    @property
    def right(self):
        return self.x + self.w

    @right.setter
    def right(self, value):
        self.x = self._cast(value) - self.w

    @property
    def bottom(self):
        return self.y + self.h

    @bottom.setter
    def bottom(self, value):
        self.y = self._cast(value) - self.h

    @property
    def centerx(self):
        return self.x + self.w // 2

    @centerx.setter
    def centerx(self, value):
        self.x = self._cast(value) - self.w // 2

    @property
    def centery(self):
        return self.y + self.h // 2

    @centery.setter
    def centery(self, value):
        self.y = self._cast(value) - self.h // 2

    @property
    def center(self):
        return (self.centerx, self.centery)

    @center.setter
    def center(self, value):
        self.centerx = value[0]
        self.centery = value[1]

    @property
    def topleft(self):
        return (self.x, self.y)

    @topleft.setter
    def topleft(self, value):
        self.x = self._cast(value[0])
        self.y = self._cast(value[1])

    @property
    def topright(self):
        return (self.right, self.y)

    @topright.setter
    def topright(self, value):
        self.right = value[0]
        self.y = self._cast(value[1])

    @property
    def bottomleft(self):
        return (self.x, self.bottom)

    @bottomleft.setter
    def bottomleft(self, value):
        self.x = self._cast(value[0])
        self.bottom = value[1]

    @property
    def bottomright(self):
        return (self.right, self.bottom)

    @bottomright.setter
    def bottomright(self, value):
        self.right = value[0]
        self.bottom = value[1]

    @property
    def midtop(self):
        return (self.centerx, self.y)

    @midtop.setter
    def midtop(self, value):
        self.centerx = value[0]
        self.y = self._cast(value[1])

    @property
    def midbottom(self):
        return (self.centerx, self.bottom)

    @midbottom.setter
    def midbottom(self, value):
        self.centerx = value[0]
        self.bottom = value[1]

    @property
    def midleft(self):
        return (self.x, self.centery)

    @midleft.setter
    def midleft(self, value):
        self.x = self._cast(value[0])
        self.centery = value[1]

    @property
    def midright(self):
        return (self.right, self.centery)

    @midright.setter
    def midright(self, value):
        self.right = value[0]
        self.centery = value[1]

    # -- collisions ---------------------------------------------------------

    def collidepoint(self, *point):
        """Say whether a point is inside. Left and top count; right and bottom don't."""
        if len(point) == 1:
            point = point[0]
        px, py = point[0], point[1]
        return self.x <= px < self.x + self.w and self.y <= py < self.y + self.h

    def colliderect(self, other):
        """Say whether this rectangle overlaps a rect, an actor or a 4-tuple."""
        ox, oy, ow, oh = _as_rect(other)
        return (
            self.x < ox + ow
            and ox < self.x + self.w
            and self.y < oy + oh
            and oy < self.y + self.h
        )

    def collidelist(self, others):
        """Return the index of the first of `others` this overlaps, or -1."""
        for index, other in enumerate(others):
            if self.colliderect(other):
                return index
        return -1

    def collidelistall(self, others):
        """Return the indexes of every one of `others` this overlaps."""
        return [i for i, other in enumerate(others) if self.colliderect(other)]

    def contains(self, other):
        """Say whether `other` is wholly inside this rectangle."""
        ox, oy, ow, oh = _as_rect(other)
        return self.x <= ox and self.y <= oy and ox + ow <= self.x + self.w and oy + oh <= self.y + self.h

    # -- new and changed rectangles -----------------------------------------

    def move(self, dx, dy=None):
        """Return a copy moved by ``(dx, dy)``."""
        if dy is None:
            dx, dy = dx
        return type(self)(self.x + dx, self.y + dy, self.w, self.h)

    def move_ip(self, dx, dy=None):
        """Move this rectangle by ``(dx, dy)``."""
        if dy is None:
            dx, dy = dx
        self.x += self._cast(dx)
        self.y += self._cast(dy)

    def inflate(self, dw, dh=None):
        """Return a copy ``dw`` wider and ``dh`` taller, with the same centre."""
        if dh is None:
            dw, dh = dw
        dw = self._cast(dw)
        dh = self._cast(dh)
        return type(self)(self.x - dw // 2, self.y - dh // 2, self.w + dw, self.h + dh)

    def inflate_ip(self, dw, dh=None):
        """Grow this rectangle by ``dw`` and ``dh`` around its centre."""
        grown = self.inflate(dw, dh)
        self.x, self.y, self.w, self.h = grown.x, grown.y, grown.w, grown.h

    def clamp(self, other):
        """Return a copy moved to lie inside `other`, centred if it doesn't fit."""
        ox, oy, ow, oh = _as_rect(other)
        if self.w >= ow:
            x = ox + ow // 2 - self.w // 2
        else:
            x = min(max(self.x, ox), ox + ow - self.w)
        if self.h >= oh:
            y = oy + oh // 2 - self.h // 2
        else:
            y = min(max(self.y, oy), oy + oh - self.h)
        return type(self)(x, y, self.w, self.h)

    def clamp_ip(self, other):
        """Move this rectangle to lie inside `other`."""
        moved = self.clamp(other)
        self.x, self.y = moved.x, moved.y

    def union(self, other):
        """Return the smallest rectangle holding this one and `other`."""
        ox, oy, ow, oh = _as_rect(other)
        left = min(self.x, ox)
        top = min(self.y, oy)
        right = max(self.x + self.w, ox + ow)
        bottom = max(self.y + self.h, oy + oh)
        return type(self)(left, top, right - left, bottom - top)

    def union_ip(self, other):
        """Grow this rectangle to hold `other` as well."""
        both = self.union(other)
        self.x, self.y, self.w, self.h = both.x, both.y, both.w, both.h


class ZRect(Rect):
    """A rectangle that keeps fractional positions and sizes, like Pygame Zero's ``ZRect``."""

    _cast = staticmethod(float)

    @property
    def centerx(self):
        return self.x + self.w / 2

    @centerx.setter
    def centerx(self, value):
        self.x = float(value) - self.w / 2

    @property
    def centery(self):
        return self.y + self.h / 2

    @centery.setter
    def centery(self, value):
        self.y = float(value) - self.h / 2

    def inflate(self, dw, dh=None):
        if dh is None:
            dw, dh = dw
        return type(self)(self.x - dw / 2, self.y - dh / 2, self.w + dw, self.h + dh)

    def clamp(self, other):
        ox, oy, ow, oh = _as_rect(other)
        if self.w >= ow:
            x = ox + ow / 2 - self.w / 2
        else:
            x = min(max(self.x, ox), ox + ow - self.w)
        if self.h >= oh:
            y = oy + oh / 2 - self.h / 2
        else:
            y = min(max(self.y, oy), oy + oh - self.h)
        return type(self)(x, y, self.w, self.h)
