# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Let a Pygame Zero script that says `import pgzrun` run on gamekit."""

import collections
import math
import random
import sys

import gamekit

__version__ = gamekit.PGZERO_VERSION
_GAMEKIT_COMPAT = True


def _offer_names():
    """Give the script the names Pygame Zero offers, so a line above ``go()`` can use them.

    A script that says ``import pgzrun`` often makes its ``Actor`` or ``Rect`` at the top level,
    before it calls `go`. The names go in ``builtins`` where there is one, as in Pygame Zero, and
    in the ``__main__`` module where there isn't. A name already there stays as it is.
    """
    try:
        import builtins as home
    except ImportError:
        import __main__ as home
    for name, obj in gamekit.builtins_for_game().items():
        if not hasattr(home, name):
            try:
                setattr(home, name, obj)
            except (AttributeError, TypeError):
                pass  # a port whose builtins can't take new names: `go` still hands the script its own


_offer_names()


class _Extended:
    """A module that answers for ``base``, with some names added or replaced.

    MicroPython's built-in modules take no new names, so a game that imports one
    gets this stand-in from ``sys.modules`` instead.
    """

    def __init__(self, base, **names):
        self._base = base
        for name, value in names.items():
            setattr(self, name, value)

    def __getattr__(self, name):
        return getattr(self._base, name)


def _shuffle(items):
    """Shuffle a list in place, as `random.shuffle` does."""
    for i in range(len(items) - 1, 0, -1):
        j = random.randrange(i + 1)
        items[i], items[j] = items[j], items[i]


def _hypot(*coords):
    """The length of the vector from the origin to ``coords``, as `math.hypot` gives."""
    return math.sqrt(sum(c * c for c in coords))


def _make_deque(native):
    """A `deque` that takes ``maxlen`` by keyword, over MicroPython's positional one."""

    def deque(iterable=(), maxlen=None):
        if maxlen is None:
            raise TypeError("deque needs a maxlen on this board")
        items = native((), maxlen, 0)
        for item in iterable:
            items.append(item)
        return items

    return deque


def _fill_gaps(registry, random, math, collections, system):
    """Add the standard-library names MicroPython lacks that games call, and raise its Python version to 3.5.

    A game that says ``from random import shuffle`` or ``deque(maxlen=200)`` fails
    on a board without them. Where the interpreter has the name already, nothing changes.
    ``registry`` is ``sys.modules``: it is where the stand-ins go.
    """
    if not hasattr(random, "shuffle"):
        registry["random"] = _Extended(random, shuffle=_shuffle)
    if not hasattr(math, "hypot"):
        registry["math"] = _Extended(math, hypot=_hypot)
    if system.version_info < (3, 5):
        # Games check for Python 3.5 and quit on MicroPython's 3.4 claim, though it runs what they use.
        registry["sys"] = _Extended(system, version_info=(3, 5, 0, "final", 0))
    try:
        collections.deque((), maxlen=1)
    except TypeError:
        registry["collections"] = _Extended(collections, deque=_make_deque(collections.deque))


_fill_gaps(sys.modules, random, math, collections, sys)


def go():
    """Start the game loop for the script that called this."""
    return gamekit.go()
