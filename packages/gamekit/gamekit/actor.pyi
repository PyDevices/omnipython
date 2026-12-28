# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
from .art import Art as Art
from .art import images as images
from .rect import ZRect as ZRect
from .screen import screen as screen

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
    opacity: float
    left: float
    right: float
    top: float
    bottom: float
    centerx: float
    centery: float
    center: tuple[float, float]
    topleft: tuple[float, float]
    topright: tuple[float, float]
    bottomleft: tuple[float, float]
    bottomright: tuple[float, float]
    midtop: tuple[float, float]
    midleft: tuple[float, float]
    midright: tuple[float, float]
    midbottom: tuple[float, float]
    def __init__(self, image, pos=None, anchor=None, **kwargs) -> None: ...
    @property
    def image(self): ...
    @image.setter
    def image(self, value) -> None: ...
    @property
    def angle(self): ...
    @angle.setter
    def angle(self, value) -> None: ...
    @property
    def scale(self): ...
    @scale.setter
    def scale(self, value) -> None: ...
    @property
    def anchor(self): ...
    @anchor.setter
    def anchor(self, value) -> None: ...
    @property
    def pos(self): ...
    @pos.setter
    def pos(self, value) -> None: ...
    @property
    def x(self): ...
    @x.setter
    def x(self, value) -> None: ...
    @property
    def y(self): ...
    @y.setter
    def y(self, value) -> None: ...
    @property
    def width(self) -> float: ...
    @width.setter
    def width(self, value: float) -> None: ...
    @property
    def height(self) -> float: ...
    @height.setter
    def height(self, value: float) -> None: ...
    @property
    def size(self): ...
    @property
    def rect(self): ...
    @rect.setter
    def rect(self, value) -> None: ...
    def distance_to(self, target):
        """Return the distance from this actor's position to an actor or point."""
    def angle_to(self, target):
        """Return the direction to an actor or point in degrees: 0 is right, 90 is up."""
    def collidepoint(self, *point):
        """Say whether a point is over the picture's rectangle."""
    def colliderect(self, other):
        """Say whether the rectangle overlaps a rect, an actor or a 4-tuple."""
    def collidelist(self, others):
        """Return the index of the first rect or actor this overlaps, or -1."""
    def collidelistall(self, others):
        """Return the indexes of all the rects or actors this overlaps."""
    def draw(self) -> None:
        """Draw the actor on the screen."""
