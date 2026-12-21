# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Import the names a Pygame Zero script expects from `pgzero`, served by gamekit."""

from gamekit import (
    PGZERO_VERSION,
    Actor,
    Rect,
    ZRect,
    animate,
    clock,
    images,
    keyboard,
    keymods,
    keys,
    mouse,
    music,
    screen,
    sounds,
    storage,
    tone,
)

__version__ = PGZERO_VERSION
_GAMEKIT_COMPAT = True

__all__ = [
    "Actor", "Rect", "ZRect", "animate", "clock", "images", "keyboard", "keymods", "keys", "mouse", "music", "screen",
    "sounds", "storage", "tone",
]
