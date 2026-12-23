# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
from _typeshed import Incomplete

from .resources import exists as exists
from .resources import read_bytes as read_bytes

DEFAULT_SIZE: int
OUTLINE_UNIT: Incomplete
SHADOW_UNIT: Incomplete

class BitmapFont:
    """pygraphics' built-in 8x8 font, enlarged by whole numbers to approach the size asked for."""
    scale: Incomplete
    line_height: Incomplete
    def __init__(self, px) -> None: ...
    def width(self, text): ...
    def line(self, text):
        """Return ``(mask, w, h)`` for one line."""

class TTFont:
    """A TrueType font from a file, drawn at a pixel size through ttfio."""
    font: Incomplete
    px: Incomplete
    ascent: Incomplete
    line_height: Incomplete
    def __init__(self, data, px) -> None: ...
    def width(self, text): ...
    def line(self, text): ...

def get_font(base, name, px):
    """Return the font ``name`` (a path or ``fonts/<name>.ttf``) at ``px`` pixels; None means the built-in one."""
def wrap(font, text, limit):
    """Split text on newlines, then break lines at spaces so none is wider than ``limit`` pixels."""
def layout(font, text, limit, align, lineheight):
    """Set text into one coverage mask. Returns ``(mask, w, h)``, which the caller must not change."""

KEYWORDS: Incomplete

def draw_text(canvas, base, text, pos=None, **kwargs):
    """Draw text on a canvas the way Pygame Zero's ``screen.draw.text`` does.

    Args:
        canvas (Canvas): Where to draw.
        base (str): The game's folder, for ``fonts/``.
        text (str): What to say; ``\\n`` starts a new line.
        pos (tuple | None): Top-left of the text unless an anchor keyword says otherwise.
        **kwargs: Any of `KEYWORDS`.
    """
def fit_fontsize(canvas, base, text, box_w, box_h, kwargs):
    """Return the largest font size whose wrapped text fits inside a box, in logical units."""
