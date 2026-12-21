# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Let a Pygame Zero script that says `import pgzrun` run on gamekit."""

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


def go():
    """Start the game loop for the script that called this."""
    return gamekit.go()
