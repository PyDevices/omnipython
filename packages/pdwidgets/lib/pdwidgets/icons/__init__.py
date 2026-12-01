# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""The icons pdwidgets ships, one module of them for each size.

An icon goes by the name it had as a module of its own, `home_filled_36dp`, and
`load` reads it from the module for its size, `_36dp`, which holds every 36 dp
icon. One file per size rather than per icon saves filesystem space: a board's
filesystem gives every file at least a whole block.
"""


def load(stem):
    """Read a shipped icon.

    Args:
        stem (str): The icon's name and size, as `home_filled_36dp`.

    Returns:
        tuple: `(WIDTH, HEIGHT, FORMAT, BITMAP)`, with `BITMAP` as `bytes`.

    Raises:
        ImportError: No icon of that name and size ships with pdwidgets.
    """
    name, _, size = stem.rpartition("_")
    try:
        icons = __import__("pdwidgets.icons._" + size, None, None, ("ICONS",)).ICONS
    except ImportError:
        icons = {}
    if name not in icons:
        raise ImportError("pdwidgets has no icon named %s" % stem)
    return icons[name]
