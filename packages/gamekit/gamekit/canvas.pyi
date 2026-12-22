# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
from _typeshed import Incomplete

from .colors import rgba as rgba
from .colors import to565 as to565

class Bitmap:
    """A picture in device pixels: RGB565 bytes and, if it has soft edges, one alpha byte a pixel.

    Args:
        w (int): Width in pixels.
        h (int): Height in pixels.
        pix (bytearray): ``w * h * 2`` bytes of native-order RGB565.
        alpha (bytearray | None): ``w * h`` bytes of opacity, or None if it is opaque.
    """
    w: Incomplete
    h: Incomplete
    pix: Incomplete
    alpha: Incomplete
    def __init__(self, w, h, pix, alpha=None) -> None: ...
    def scaled(self, nw, nh):
        """Return a copy resized to ``nw`` by ``nh`` by nearest pixel."""
    def flipped(self, horizontal, vertical):
        """Return a mirrored copy."""
    def rotated(self, degrees):
        """Return a copy turned counter-clockwise by ``degrees``, grown to hold every corner.

        The new corners are transparent. Pixels are taken from the nearest source pixel.
        """

class Canvas:
    """The framebuffer a game draws into, and the transform from its logical size.

    A game's ``WIDTH`` and ``HEIGHT`` are the logical canvas. It is scaled by the largest
    factor that fits the screen and centred, and the bars left over stay black. Everything
    takes logical coordinates and turns them into device pixels here, so art is baked at the
    device size once and never resized per frame. When the logical size equals the screen,
    the scale is 1 and nothing is converted.

    Args:
        width (int): Logical width.
        height (int): Logical height.
        screen_w (int | None): Device width, ``width`` if omitted.
        screen_h (int | None): Device height, ``height`` if omitted.
    """
    width: Incomplete
    height: Incomplete
    screen_w: Incomplete
    screen_h: Incomplete
    scale: Incomplete
    out_w: Incomplete
    out_h: Incomplete
    ox: Incomplete
    oy: Incomplete
    buf: Incomplete
    fb: Incomplete
    letterboxed: Incomplete
    def __init__(self, width, height, screen_w=None, screen_h=None, buf=None) -> None: ...
    def rebind(self, buf, sync_from=None) -> None:
        """Draw into ``buf`` from now on, which must hold ``screen_w * screen_h * 2`` bytes.

        Args:
            buf (bytearray | memoryview): The new buffer to draw into.
            sync_from (bytearray | memoryview | None): The picture on show, which ``buf`` is
                brought up to date with before the first draw that doesn't replace it all. A
                frame that starts with `clear` never pays for the copy.
        """
    def sync(self) -> None:
        """Copy the picture on show into the buffer, if it hasn't been yet, so a frame can build on it."""
    def covered(self) -> None:
        """Say the whole logical canvas is about to be repainted, so the old picture isn't needed."""
    def dx(self, x):
        """Device column of a logical x."""
    def dy(self, y):
        """Device row of a logical y."""
    def ds(self, length):
        """Device length of a logical length, at least 1 for anything above 0."""
    def logical(self, px, py):
        """Logical point under a device pixel."""
    def device_rect(self, x, y, w, h):
        """Device ``(x, y, w, h)`` for a logical rectangle; edges round, so neighbours tile."""
    def bars(self) -> None:
        """Paint the letterbox bars black."""
    def clear(self, color=(0, 0, 0)) -> None:
        """Fill the whole logical canvas with a colour."""
    def fill_rect(self, x, y, w, h, color) -> None:
        """Fill a logical rectangle, blending if the colour has an alpha below 255."""
    def pixel(self, x, y, color) -> None:
        """Set one device pixel at a logical point, ignoring any alpha."""
    def get_pixel(self, x, y):
        """Return ``(r, g, b)`` at a logical point.

        Raises:
            IndexError: If the point is outside the canvas, as ``pygame``'s ``get_at`` does.
        """
    def line(self, x0, y0, x1, y1, color, width: int = 1) -> None:
        """Draw a line between logical points, about ``width`` logical units thick."""
    def rect_outline(self, x, y, w, h, color, width: int = 1) -> None:
        """Draw the edge of a logical rectangle."""
    def circle(self, x, y, radius, color, width: int = 1, filled: bool = False) -> None:
        """Draw a circle at a logical centre."""
    def blend_mask(self, mask, mw, mh, x, y, rgb, opacity: int = 255) -> None:
        """Draw one colour through a coverage mask whose top-left sits at device ``(x, y)``.

        Args:
            mask (bytes): ``mw * mh`` bytes, 0 for nothing and 255 for solid.
            rgb (tuple): ``(r, g, b)`` or a per-row list of them, ``mh`` long.
            opacity (int): 0 to 255, multiplied into the mask.
        """
    def blit(self, bitmap, x, y, opacity: int = 255) -> None:
        """Draw a bitmap with its top-left at device ``(x, y)``, through its alpha and ``opacity``."""
    def blit_turned(self, bitmap, cx, cy, scale, degrees, opacity: int = 255, flip=None):
        """Draw a bitmap scaled and turned about device ``(cx, cy)`` with pygraphics, if it can.

        Uses ``FrameBuffer.blit_blend(buf, alpha, x, y, w, h, scale, scale_y, angle, opacity)``,
        which turns counter-clockwise like ``Actor.angle``. Returns False without drawing when
        pygraphics has no such method, or the result would cross the letterbox bars; the
        caller then draws a bitmap baked at that size and angle.

        Args:
            bitmap (Bitmap): The picture at its own size.
            cx (int): Device x of the picture's centre.
            cy (int): Device y of the picture's centre.
            scale (float): Device pixels per picture pixel.
            degrees (float): Counter-clockwise turn.
            opacity (int): 0 to 255.
            flip (tuple | None): ``(horizontal, vertical)``.
        """
    def snapshot(self):
        """Return the framebuffer's bytes, for tests and screenshots."""
