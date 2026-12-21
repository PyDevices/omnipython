# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Import the names a Pygame Zero script expects from `pgzero`, served by gamekit."""

from gamekit import (
    Actor,
    Rect,
    ZRect,
    animate,
    clock,
    images,
    keyboard,
    keys,
    mouse,
    music,
    screen,
    sounds,
    storage,
    tone,
)

globals()["__version__"] = "1.2.1"

__all__ = [
    "Actor", "Rect", "ZRect", "animate", "clock", "images", "keyboard", "keys", "mouse", "music", "screen",
    "sounds", "storage", "tone",
]
