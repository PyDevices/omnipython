# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
from _typeshed import Incomplete

from .canvas import Bitmap as Bitmap
from .canvas import Canvas as Canvas
from .colors import rgba as rgba
from .rect import Rect as Rect

class Surface:
    """A drawable canvas with the few ``pygame.Surface`` calls games reach for.

    ``screen.surface`` is one over the screen. ``Surface((w, h))`` makes an off-screen one.

    Args:
        size (tuple | Canvas): ``(w, h)`` for a new off-screen surface, or a canvas to wrap.
    """
    canvas: Incomplete
    alpha: Incomplete
    def __init__(self, size, alpha: bool = False) -> None: ...
    def mark(self, x, y, w, h, opacity: int = 255) -> None:
        """Set the opacity of a rectangle of pixels, if this surface has transparency."""
    def get_width(self): ...
    def get_height(self): ...
    def get_size(self): ...
    def get_rect(self, **kwargs): ...
    def set_at(self, pos, color) -> None:
        """Set one pixel."""
    def get_at(self, pos):
        """Return the ``(r, g, b)`` of one pixel."""
    def fill(self, color, rect=None) -> None:
        """Fill the whole surface, or just ``rect``; a colour with an alpha below 255 blends."""
    def blit(self, source, pos) -> None:
        """Draw a picture, another surface or a name from ``images`` with its top-left at ``pos``."""

class ScreenDraw:
    """``screen.draw``: shapes and text."""
    def __init__(self, screen) -> None: ...
    def line(self, start, end, color, width: int = 1) -> None:
        """Draw a line."""
    def rect(self, rect, color, width: int = 1) -> None:
        """Draw the edge of a rectangle."""
    def filled_rect(self, rect, color) -> None:
        """Fill a rectangle."""
    def circle(self, pos, radius, color, width: int = 1) -> None:
        """Draw the edge of a circle."""
    def filled_circle(self, pos, radius, color) -> None:
        """Fill a circle."""
    def text(self, text, pos=None, **kwargs):
        """Draw text. See `gamekit.text.KEYWORDS` for the options.

        Example::

            screen.draw.text("Score 10", midtop=(400, 10), fontsize=40, color="orange",
                             shadow=(1, 1), scolor="black")
        """
    def textbox(self, text, rect, **kwargs):
        """Draw text at the largest size that fits a rectangle, centred in it."""

class Screen:
    """The game's screen. A game doesn't make one: it uses ``screen``.

    Attributes:
        canvas (Canvas | None): What is drawn into, set when a game starts.
        base (str): The game's folder, where ``fonts/`` is.
        draw (ScreenDraw): Shapes and text.
    """
    canvas: Incomplete
    base: str
    draw: Incomplete
    def __init__(self) -> None: ...
    @property
    def width(self): ...
    @property
    def height(self): ...
    @property
    def surface(self):
        """A `Surface` over the screen, for code that draws with ``pygame.draw``."""
    def bounds(self):
        """Return the screen as a `Rect`."""
    def clear(self) -> None:
        """Fill the screen with black."""
    def fill(self, color, gcolor=None) -> None:
        """Fill the screen with a colour, or with a top-to-bottom gradient when ``gcolor`` is given."""
    def blit(self, image, pos) -> None:
        """Draw a picture from ``images``, an `Art` or a surface with its top-left at ``pos``."""

screen: Incomplete
