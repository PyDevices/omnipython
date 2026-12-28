# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Run a Pygame Zero game on a board or a desktop.

Write ``draw()``, ``update()`` and ``on_*`` functions the way Pygame Zero describes, with
``Actor``, ``screen``, ``keyboard``, ``clock``, ``sounds`` and the rest supplied, then
``gamekit.run("game.py")``. The game's ``WIDTH`` and ``HEIGHT`` are scaled to whatever
framebuffer screen is there, and an SVG in ``images/`` is drawn at the screen's own size. On an
ESP32-P4 a game smaller than the screen draws at its own size and the finished frame is enlarged
by the pixel accelerator, so an SVG is then drawn at the game's size.

Example::

    import gamekit

    gamekit.run("game.py")
"""

from .actor import Actor
from .animation import Animation, animate
from .art import ROTATION_STEP, Art, images
from .audio import Sound, music, sounds, tone
from .canvas import Bitmap, Canvas
from .clock import Clock, clock
from .colors import rgba
from .hooks import call_hook, params_of, parse_defs
from .inputs import GamepadMap, Keymods, TouchMap, keyboard, keymods, keys, mouse
from .rect import Rect, ZRect
from .runner import PGZERO_VERSION, Game, Quit, builtins_for_game, exit, go, run
from .screen import Screen, Surface, screen
from .storage import Storage, storage

__all__ = [
    "PGZERO_VERSION",
    "ROTATION_STEP",
    "Actor",
    "Animation",
    "Art",
    "Bitmap",
    "Canvas",
    "Clock",
    "Game",
    "GamepadMap",
    "Keymods",
    "Quit",
    "Rect",
    "Screen",
    "Sound",
    "Storage",
    "Surface",
    "TouchMap",
    "ZRect",
    "animate",
    "builtins_for_game",
    "call_hook",
    "clock",
    "exit",
    "go",
    "images",
    "keyboard",
    "keymods",
    "keys",
    "mouse",
    "music",
    "params_of",
    "parse_defs",
    "rgba",
    "run",
    "screen",
    "sounds",
    "storage",
    "tone",
]
