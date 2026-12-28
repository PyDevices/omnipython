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
# On CPython, gamekit's runner looks for this exact line in the first 1024
# characters of the file before it imports it: keep it up here.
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


def _islice(iterable, *args):
    """The items of ``iterable`` from ``start`` to ``stop`` by ``step``, as `itertools.islice` gives."""
    if not 1 <= len(args) <= 3:
        raise TypeError("islice expected 2 to 4 arguments")
    start, stop, step = (0, args[0], 1) if len(args) == 1 else (args[0] or 0, args[1], 1)
    if len(args) == 3 and args[2] is not None:
        step = args[2]
    if start < 0 or (stop is not None and stop < 0) or step < 1:
        raise ValueError("islice bounds must be non-negative and step at least 1")
    return _islice_items(iter(iterable), start, stop, step)


def _islice_items(items, start, stop, step):
    """Yield for ``_islice``, which has checked its arguments already so a bad one fails at the call."""
    skipped = 0
    try:
        while stop is None or start < stop:
            while skipped < start:
                next(items)
                skipped += 1
            yield next(items)
            skipped += 1
            start += step
    except StopIteration:
        return


def _product(*iterables, repeat=1):
    """Every tuple that takes one item from each of ``iterables``, as `itertools.product` gives."""
    pools = [tuple(pool) for pool in iterables] * repeat
    picks = [()]
    for pool in pools:
        picks = [pick + (item,) for pick in picks for item in pool]
    return iter(picks)


def _cycle(iterable):
    """The items of ``iterable`` again and again, as `itertools.cycle` gives."""
    saved = []
    for item in iterable:
        saved.append(item)
        yield item
    while saved:
        for item in saved:
            yield item


class _Itertools:
    """A stand-in for a board with no `itertools` at all."""

    islice = staticmethod(_islice)
    product = staticmethod(_product)
    cycle = staticmethod(_cycle)


def _itemgetter(first, *rest):
    """Return a key function for one index or a tuple of indices."""
    if not rest:
        return lambda obj: obj[first]
    indices = (first,) + rest
    return lambda obj: tuple(obj[index] for index in indices)


class _Operator:
    itemgetter = staticmethod(_itemgetter)


def _supply_operator(registry, module):
    if module is None:
        registry["operator"] = _Operator
    elif not hasattr(module, "itemgetter"):
        registry["operator"] = _Extended(module, itemgetter=_itemgetter)


def _fill_gaps(registry, random, math, collections, system, itertools):
    """Add the standard-library names MicroPython lacks that games call, and raise its Python version to 3.6.

    A game that says ``from random import shuffle`` or ``deque(maxlen=200)`` fails
    on a board without them. Where the interpreter has the name already, nothing changes.
    ``registry`` is ``sys.modules``: it is where the stand-ins go. ``itertools`` is that module, or
    None on a board that has none.
    """
    if not hasattr(random, "shuffle"):
        # A star import reads the stand-in's own names and misses those served by __getattr__.
        functions = {name: getattr(random, name) for name in dir(random) if not name.startswith("_")}
        registry["random"] = _Extended(random, shuffle=_shuffle, **functions)
    if not hasattr(math, "hypot"):
        registry["math"] = _Extended(math, hypot=_hypot)
    if system.version_info < (3, 6):
        # Games check for Python 3.5 or 3.6 and quit on MicroPython's 3.4 claim, though it runs what they use.
        registry["sys"] = _Extended(system, version_info=(3, 6, 0, "final", 0))
    try:
        collections.deque((), maxlen=1)
    except TypeError:
        registry["collections"] = _Extended(collections, deque=_make_deque(collections.deque))
    if itertools is None:
        registry["itertools"] = _Itertools
    else:
        missing = {name: getattr(_Itertools, name) for name in ("islice", "product", "cycle") if not hasattr(itertools, name)}
        if missing:
            registry["itertools"] = _Extended(itertools, **missing)


try:
    import itertools
except ImportError:
    itertools = None

try:
    import operator
except ImportError:
    operator = None

_supply_operator(sys.modules, operator)
_fill_gaps(sys.modules, random, math, collections, sys, itertools)


def go():
    """Start the game loop for the script that called this."""
    return gamekit.go()
