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



class _Version:
    """The version string for a board whose `str` has no `isnumeric`, which games call on its parts."""

    class _Part(str):
        def isnumeric(self):
            return self.isdigit()

    def __init__(self, text):
        self._text = text

    def split(self, *args):
        return [self._Part(part) for part in self._text.split(*args)]

    def __str__(self):
        return self._text

    __repr__ = __str__


def _version(text, has_isnumeric):
    return text if has_isnumeric else _Version(text)


__version__ = _version(PGZERO_VERSION, hasattr("", "isnumeric"))
_GAMEKIT_COMPAT = True

__all__ = [
    "Actor", "Rect", "ZRect", "animate", "clock", "images", "keyboard", "keymods", "keys", "mouse", "music", "screen",
    "sounds", "storage", "tone",
]
