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

# gamekit's runner finds this flag only in the first 1024 bytes of the file: keep it up here.
_GAMEKIT_COMPAT = True


class _Version(str):
    """The version string for a board whose `str` has no `isnumeric`, which games call on its parts.

    It is a `str`, so it compares, concatenates and searches like one. MicroPython's `str` methods
    refuse a subclass, so `split` joins it into a plain `str` first.
    """

    class _Part(str):
        def isnumeric(self):
            return self.isdigit()

    def split(self, *args):
        return [self._Part(part) for part in "".join(self).split(*args)]

    def __hash__(self):
        return hash("".join(self))


def _version(text, has_isnumeric):
    return text if has_isnumeric else _Version(text)


__version__ = _version(PGZERO_VERSION, hasattr("", "isnumeric"))

__all__ = [
    "Actor", "Rect", "ZRect", "animate", "clock", "images", "keyboard", "keymods", "keys", "mouse", "music", "screen",
    "sounds", "storage", "tone",
]
