# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Play and record animated GIFs on CPython, the same API as MicroPython's built-in `gifio`."""

from types import TracebackType
from typing import BinaryIO

RGB565: int
RGB565_SWAPPED: int
BGR565: int
BGR565_SWAPPED: int
L8: int
GS8: int

_Buffer = bytes | bytearray | memoryview

class OnDiskGif:
    """Play a GIF a frame at a time into one RGB565 buffer.

    A canvas of more than 1,073,741,823 pixels raises ValueError."""

    def __init__(self, file: str | BinaryIO) -> None: ...
    def __enter__(self) -> OnDiskGif: ...
    def __exit__(
        self, exc_type: type[BaseException] | None, exc_value: BaseException | None, traceback: TracebackType | None
    ) -> None: ...
    def deinit(self) -> None:
        """Let go of the GIF; a `bitmap` you kept still holds the last frame."""
    @property
    def width(self) -> int: ...
    @property
    def height(self) -> int: ...
    @property
    def bitmap(self) -> bytearray:
        """The current frame as native-order RGB565, redrawn in place by `next_frame`."""
    @property
    def palette(self) -> None: ...
    @property
    def duration(self) -> float:
        """Seconds for one pass: the sum of the delays `next_frame` returns. It stops at 2,147,483.647."""
    @property
    def frame_count(self) -> int: ...
    @property
    def min_delay(self) -> float: ...
    @property
    def max_delay(self) -> float: ...
    def next_frame(self) -> float:
        """Draw the next frame into `bitmap`; return the seconds to show it."""

class GifWriter:
    """Record RGB565, BGR565 or grey frames to a GIF file.

    `width` and `height` are 1 to 65535 each, and `width * height` at most
    1,073,741,823 pixels; more raises ValueError."""

    def __init__(
        self,
        file: str | BinaryIO,
        width: int,
        height: int,
        colorspace: int,
        loop: bool = True,
        dither: bool = False,
    ) -> None: ...
    def __enter__(self) -> GifWriter: ...
    def __exit__(
        self, exc_type: type[BaseException] | None, exc_value: BaseException | None, traceback: TracebackType | None
    ) -> None: ...
    def __del__(self) -> None: ...
    def deinit(self) -> None:
        """End the GIF; close the file if the writer opened it."""
    def add_frame(self, bitmap: _Buffer, delay: float = 0.1) -> None:
        """Add a frame of `width * height` pixels, shown for `delay` seconds."""
