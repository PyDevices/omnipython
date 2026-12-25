# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
from _typeshed import Incomplete

from .canvas import Bitmap as Bitmap
from .resources import Folder as Folder
from .resources import read_bytes as read_bytes

ROTATION_STEP: int

def png_alpha(data, width, height):
    """Read a PNG's transparency, one byte a pixel, or None if it has none.

    For a ``pngio`` that gives colour only. This walks the file's own chunks for the alpha
    channel of an 8-bit RGBA, grey-with-alpha or palette-with-``tRNS`` picture.

    Args:
        data (bytes): The whole PNG file.
        width (int): Its width.
        height (int): Its height.

    Returns:
        (bytearray | None): ``width * height`` opacity bytes.
    """
def load_interlaced_png(data):
    """Decode an 8-bit interlaced PNG to a `Bitmap`; ``pngio`` reads only plain ones."""
def load_bmp(data):
    """Decode a BMP of 8, 24 or 32 bits a pixel to a `Bitmap`, with alpha when it is 32-bit and uses it."""

class Art:
    """One named picture: its design size, and its bitmaps at the sizes a game asked for.

    Args:
        name (str): The name it was looked up by.
        logical (tuple): ``(w, h)`` in the game's own coordinates.
        svg (bytes | None): The vector source, when there is one.
        bitmap (Bitmap | None): The decoded source pixels of a PNG or JPEG.
    """
    name: Incomplete
    svg: Incomplete
    source: Incomplete
    def __init__(self, name, logical, svg=None, bitmap=None) -> None: ...
    @property
    def is_vector(self): ...
    def size_at(self, degrees):
        """Logical ``(w, h)`` of the picture turned by ``degrees``."""
    def bitmap(self, scale, degrees: int = 0, flip=None):
        """Return the picture for a canvas scale, turned to the nearest ``ROTATION_STEP``.

        Args:
            scale (float): The canvas's logical-to-device scale, times any actor scale.
            degrees (float): Counter-clockwise turn.
            flip (tuple | None): ``(horizontal, vertical)``.
        """

def load_png(data):
    """Decode PNG bytes to a `Bitmap`, with alpha when the file carries it."""
def load_jpeg(data):
    """Decode JPEG bytes to an opaque `Bitmap`."""
def load_art(name, path):
    """Read one picture file into an `Art`.

    ``.svg`` files keep their vector source; ``.png`` and ``.jpg`` are decoded once.
    """

class Images(Folder):
    """``images.<name>``: look a picture up in the ``images`` folder the first time it is used.

    An ``.svg`` of a name is preferred over a ``.png`` or ``.jpg`` of the same name.
    """
    kind: str
    folder: str
    extensions: Incomplete
    def load(self, name):
        """Return the `Art` called ``name``, loading it if this is the first ask."""
    def blank(self, size):
        """Return an `Art` of one transparent pixel stretched to ``size``, for ``Surface`` canvases."""

images: Incomplete
