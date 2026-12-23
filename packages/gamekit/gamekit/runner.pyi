# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
from _typeshed import Incomplete

from .actor import Actor as Actor
from .animation import animate as animate
from .art import images as images
from .canvas import Canvas as Canvas
from .clock import clock as clock
from .hooks import call_hook as call_hook
from .hooks import params_of as params_of
from .hooks import parse_defs as parse_defs
from .inputs import GamepadMap as GamepadMap
from .inputs import TouchMap as TouchMap
from .inputs import keyboard as keyboard
from .inputs import keymods as keymods
from .inputs import keys as keys
from .inputs import mouse as mouse
from .rect import Rect as Rect
from .rect import ZRect as ZRect
from .screen import screen as screen
from .storage import storage as storage

PGZERO_VERSION: str
DEFAULT_WIDTH: int
DEFAULT_HEIGHT: int
FIXED_STEP: Incomplete

class Quit(Exception):
    """Raised by ``exit()`` to end the game."""

def exit(*args) -> None:
    """End the game."""
def builtins_for_game():
    """Return the names a Pygame Zero script uses without importing them."""

class Game:
    """One running Pygame Zero script.

    Args:
        namespace (dict): The script's globals. Missing built-in names are added to it.
        base (str): The folder holding ``images/``, ``sounds/``, ``music/`` and ``fonts/``.
        display (displaydev.DisplayDriver | None): Where to show it. If omitted, the board's
            ``board_config.display_drv``, or a desktop window of the game's own size.
        events (callable | None): Returns a list of ``inputevents`` or None. If omitted,
            the display's ``get_events``.
        touch (bool): Treat touches as the arrows and space.
        source (str | None): The script's text, to read its ``def`` lines.
        fps (int): Frames a second to aim for.
    """
    ns: Incomplete
    base: Incomplete
    display: Incomplete
    events: Incomplete
    touch: Incomplete
    fps: Incomplete
    table: Incomplete
    running: bool
    started: bool
    canvas: Incomplete
    frames: int
    loop: bool
    limit: Incomplete
    def __init__(self, namespace, base: str = '.', display=None, events=None, touch: bool = False, source=None, fps: int = 60, reset: bool = True) -> None: ...
    def start(self) -> None:
        """Read ``WIDTH``, ``HEIGHT``, ``TITLE`` and optional ``CONTROLS``, then open the display."""
    def handle_event(self, e) -> None:
        """Update input state and call the hook for one ``inputevents`` event."""
    def poll_events(self) -> None:
        """Handle every event waiting."""
    def update(self, dt) -> None:
        """Run one frame of game logic: input, timers, animation, then the script's ``update``."""
    def draw(self) -> None:
        """Present a frame of the controls card or call the script's ``draw``."""
    def present(self) -> None:
        """Send the canvas to the display."""
    def step(self, dt=...) -> None:
        """Do one update and one draw. For tests, and for a host that owns the loop."""
    def close(self) -> None:
        """Take the game names back out of ``builtins`` and stop any browser timer."""
    def go(self):
        """What ``pgzrun.go()`` does: run the loop, or just open the display if ``run`` was told not to loop."""
    def mainloop(self, frames=None):
        """Run until the window closes, ``exit()`` is called or the frame limit is reached.

        In a browser page this returns at once: the page keeps the thread, and the game draws one
        frame at a time from its timer until it ends. Check ``running`` to see whether it has.
        """

def go():
    """Start the loop for the running game, or for the ``__main__`` script if none is running."""
def run(target, display=None, events=None, touch: bool = False, base=None, fps: int = 60, frames=None, pygame=None, start_loop: bool = True):
    """Run a Pygame Zero script.

    A script's optional ``CONTROLS`` list of ``(control, action)`` string pairs
    is shown on its first frame and dismissed by a key press, click or tap.

    Args:
        target (str | module | dict): A path to the script, a module, or a namespace dict.
        display (displaydev.DisplayDriver | None): Where to show it. If omitted, the board's
            display or a desktop window.
        events (callable | None): Returns a list of ``inputevents`` or None.
        touch (bool): Treat touches as the arrows and space.
        base (str | None): Folder holding ``images/`` and friends, the script's folder if omitted.
        fps (int): Frames a second to aim for.
        frames (int | None): Stop after this many frames, including time spent on the controls card.
        pygame (module | None): A module to offer scripts as ``import pygame``, for a desktop
            where the real pygame would get in the way.
        start_loop (bool): False returns the `Game` before its first frame, so a host can step it.

    Returns:
        (Game): The game, after its loop ends (or before it begins, with ``start_loop=False``).
    """
