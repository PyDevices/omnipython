# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
def rgba(color):
    """Return (r, g, b, a) for a colour name, #rrggbb string, 0xrrggbb int or tuple.

    Args:
        color (str | int | tuple | list): The colour.

    Returns:
        (tuple): Four ints from 0 to 255.

    Raises:
        ValueError: If a name or string isn't a colour.
    """
def rgb(color):
    """Return (r, g, b) for any colour `rgba` accepts."""
def to565(r, g, b):
    """Pack three 0-255 channels into an RGB565 int."""
