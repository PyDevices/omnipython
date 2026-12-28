# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# Board code formats with %, as the other board libraries do.
# ruff: noqa: UP031

"""`Actor`: a picture with a position, an anchor and an angle."""

import math

from .art import Art, images
from .rect import ZRect
from .screen import screen

_RECT_NAMES = (
    "left", "right", "top", "bottom", "centerx", "centery", "center", "topleft", "topright",
    "bottomleft", "bottomright", "midtop", "midleft", "midright", "midbottom",
)
_X_ANCHORS = {"left": 0.0, "center": 0.5, "middle": 0.5, "right": 1.0}
_Y_ANCHORS = {"top": 0.0, "center": 0.5, "middle": 0.5, "bottom": 1.0}


def _number(value):
    """Keep an int and make anything else a float."""
    return value if type(value) is int else float(value)


def _target_pos(target):
    pos = getattr(target, "pos", None)
    return pos if pos is not None else target


class Actor:
    """A picture you can move, turn and draw: ``Actor("alien", pos=(100, 50))``.

    The picture is looked up by name in ``images``. Set any position name on it, such as
    ``topleft``, ``midbottom`` or ``center``, in the constructor or later. ``pos``, ``x`` and
    ``y`` are the anchor point, which is the middle of the picture unless you pass ``anchor``.

    Args:
        image (str | Art): The picture's name.
        pos (tuple | None): Where the anchor goes.
        anchor (tuple | None): ``("center", "bottom")`` or a pixel offset from the top-left.
        **kwargs: Position names such as ``topleft=(0, 0)``, or any other attribute to set.

    Attributes:
        angle (float): Degrees turned counter-clockwise.
        opacity (float): 0.0 to 1.0.
        scale (float): Size multiplier.
        width (float): Width of the bounding box in game pixels. Setting it scales the picture.
        height (float): Height of the bounding box in game pixels. Setting it scales the picture.
    """

    def __init__(self, image, pos=None, anchor=None, **kwargs):
        self._rect = ZRect(0, 0, 1, 1)
        self._pos = [0.0, 0.0]
        self._image = None
        self._art = None
        self._angle = 0.0
        self._scale = 1.0
        self._anchor_spec = anchor if anchor is not None else ("center", "center")
        self._anchor = (0.0, 0.0)
        self._flip = None
        self._command = None
        self._queued = -1
        self.opacity = 1.0
        self.image = image
        if pos is not None:
            self.pos = pos
        for key, value in kwargs.items():
            setattr(self, key, value)

    # -- the picture --------------------------------------------------------

    @property
    def image(self):
        return self._image

    @image.setter
    def image(self, value):
        art = value if isinstance(value, Art) else images.get(value)
        self._image = value
        self._art = art
        self._refit(keep=self._pos)

    @property
    def angle(self):
        return self._angle

    @angle.setter
    def angle(self, value):
        self._angle = float(value)
        self._refit(keep=self._pos)

    @property
    def scale(self):
        return self._scale

    @scale.setter
    def scale(self, value):
        self._scale = float(value)
        self._refit(keep=self._pos)

    @property
    def anchor(self):
        """The point ``pos`` names: ``("center", "bottom")`` or a pixel offset from the top-left."""
        return self._anchor_spec

    @anchor.setter
    def anchor(self, value):
        ax, ay = value
        if isinstance(ax, str) and ax not in _X_ANCHORS:
            raise ValueError("anchor x must be one of %s or a number, not %r" % (sorted(_X_ANCHORS), ax))
        if isinstance(ay, str) and ay not in _Y_ANCHORS:
            raise ValueError("anchor y must be one of %s or a number, not %r" % (sorted(_Y_ANCHORS), ay))
        self._anchor_spec = (ax, ay)
        # The anchor point stays where it is and the picture moves around it.
        self._refit(keep=self._pos)

    def _anchor_px(self):
        """Anchor offset from the unturned picture's top-left, in logical units."""
        art = self._art
        spec = self._anchor_spec
        ax, ay = spec
        w = art.w * self._scale
        h = art.h * self._scale
        px = _X_ANCHORS[ax] * w if isinstance(ax, str) else float(ax) * self._scale
        py = _Y_ANCHORS[ay] * h if isinstance(ay, str) else float(ay) * self._scale
        return px, py

    def _refit(self, keep):
        """Recompute the rectangle after the picture, angle or scale changed, holding the anchor still."""
        art = self._art
        w = art.w * self._scale
        h = art.h * self._scale
        px, py = self._anchor_px()
        rad = math.radians(self._angle)
        cos_a = math.cos(rad)
        sin_a = math.sin(rad)
        nw = abs(w * cos_a) + abs(h * sin_a)
        nh = abs(w * sin_a) + abs(h * cos_a)
        # The anchor turns about the picture's centre, counter-clockwise on screen.
        vx = px - w / 2.0
        vy = py - h / 2.0
        ax = vx * cos_a + vy * sin_a + nw / 2.0
        ay = -vx * sin_a + vy * cos_a + nh / 2.0
        if not self._angle and self._scale == 1:  # whole-pixel anchors stay ints, so moves allocate no floats
            ax = int(ax) if ax % 1 == 0 else ax
            ay = int(ay) if ay % 1 == 0 else ay
        self._anchor = (ax, ay)
        rect = self._rect
        rect.w = nw
        rect.h = nh
        rect.x = keep[0] - ax
        rect.y = keep[1] - ay

    # -- position names -----------------------------------------------------

    def _sync_pos(self):
        rect = self._rect
        self._pos[0] = rect.x + self._anchor[0]
        self._pos[1] = rect.y + self._anchor[1]

    @property
    def pos(self):
        return tuple(self._pos)

    @pos.setter
    def pos(self, value):
        x, y = _number(value[0]), _number(value[1])
        self._rect.x = x - self._anchor[0]
        self._rect.y = y - self._anchor[1]
        self._pos[0] = x
        self._pos[1] = y

    @property
    def x(self):
        return self._pos[0]

    @x.setter
    def x(self, value):
        value = _number(value)
        self._pos[0] = value
        self._rect.x = value - self._anchor[0]

    @property
    def y(self):
        return self._pos[1]

    @y.setter
    def y(self, value):
        value = _number(value)
        self._pos[1] = value
        self._rect.y = value - self._anchor[1]

    @property
    def width(self):
        return self._rect.w

    @width.setter
    def width(self, value):
        self._scale_to(value, self._art.w, self._art.h)

    @property
    def height(self):
        return self._rect.h

    @height.setter
    def height(self, value):
        self._scale_to(value, self._art.h, self._art.w)

    def _scale_to(self, value, along, across):
        """Set one axis of the turned bounds while keeping the picture's proportions."""
        size = float(value)
        if not 0 < size < float("inf"):
            raise ValueError("actor dimensions must be positive and finite")
        rad = math.radians(self._angle)
        self.scale = size / (abs(along * math.cos(rad)) + abs(across * math.sin(rad)))

    @property
    def size(self):
        return (self._rect.w, self._rect.h)

    @property
    def rect(self):
        return self._rect

    @rect.setter
    def rect(self, value):
        self._rect.x, self._rect.y = value[0], value[1]
        self._sync_pos()

    # -- measuring and colliding --------------------------------------------

    def distance_to(self, target):
        """Return the distance from this actor's position to an actor or point."""
        tx, ty = _target_pos(target)
        dx, dy = tx - self._pos[0], ty - self._pos[1]
        return math.sqrt(dx * dx + dy * dy)  # MicroPython has no math.hypot

    def angle_to(self, target):
        """Return the direction to an actor or point in degrees: 0 is right, 90 is up."""
        tx, ty = _target_pos(target)
        return math.degrees(math.atan2(-(ty - self._pos[1]), tx - self._pos[0]))

    def collidepoint(self, *point):
        """Say whether a point is over the picture's rectangle."""
        return self._rect.collidepoint(*point)

    def colliderect(self, other):
        """Say whether the rectangle overlaps a rect, an actor or a 4-tuple."""
        return self._rect.colliderect(other)

    def collidelist(self, others):
        """Return the index of the first rect or actor this overlaps, or -1."""
        return self._rect.collidelist(others)

    def collidelistall(self, others):
        """Return the indexes of all the rects or actors this overlaps."""
        return self._rect.collidelistall(others)

    # -- drawing ------------------------------------------------------------

    def draw(self):
        """Draw the actor on the screen."""
        canvas = screen.canvas
        if canvas is None:
            raise RuntimeError("Actor.draw() needs a running game or a screen")
        rect = self._rect
        if (canvas._batch is not None and canvas._sync_from is None and canvas.scale == 1
                and self._scale == 1 and not self._angle and not self._flip and self.opacity == 1
                and self._queue(canvas, rect)):
            return
        scale = canvas.scale * self._scale
        # Centre the picture on the logical rectangle so rounding never drifts it.
        cx = canvas.dx(rect.x + rect.w / 2.0)
        cy = canvas.dy(rect.y + rect.h / 2.0)
        opacity = round(max(0.0, min(1.0, self.opacity)) * 255)
        if not opacity:
            return
        source = self._art.source
        turned = source is not None and (self._angle % 360 or scale != 1)
        if (turned and canvas._batch is not None and not self._angle and not self._flip
                and scale > 0 and canvas._scaled_actor(source, cx, cy, scale, opacity)):
            return
        if turned and canvas.blit_turned(source, cx, cy, scale, self._angle, opacity, self._flip):
            return
        bm = self._art.bitmap(scale, self._angle, self._flip)
        canvas.blit(bm, cx - bm.w // 2, cy - bm.h // 2, opacity)

    def _queue(self, canvas, rect):
        """Queue the plain picture, reusing last frame's record unless it is still queued. False if it can't."""
        bitmap = self._art.source
        if bitmap is None or self._art.svg is not None:
            return False
        x, y = rect.x, rect.y
        # A whole-pixel position of an even-sized picture needs no rounding.
        if type(x) is not int or bitmap.w & 1 or rect.w != bitmap.w:
            x = round(x + rect.w / 2.0) - bitmap.w // 2
        if type(y) is not int or bitmap.h & 1 or rect.h != bitmap.h:
            y = round(y + rect.h / 2.0) - bitmap.h // 2
        row = self._command
        if row is None or self._queued == canvas._drawn:
            self._command = row = [None] * 6
        row[0], row[1], row[2], row[3], row[4], row[5] = bitmap.pix, bitmap.alpha, x, y, bitmap.w, bitmap.h
        self._queued = canvas._drawn
        canvas._batch.append(row)
        return True


def _rect_property(name):
    def get(self):
        return getattr(self._rect, name)

    def put(self, value):
        setattr(self._rect, name, value)
        self._sync_pos()

    return property(get, put)


# One property for each position name: ``actor.topleft = (0, 0)`` moves the whole actor. A
# property each, not ``__setattr__``, so any other attribute works on MicroPython too.
for _name in _RECT_NAMES:
    setattr(Actor, _name, _rect_property(_name))
