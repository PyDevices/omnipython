# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
from _typeshed import Incomplete
from collections.abc import Callable
from typing import Literal

from audiodev import AudioFormat
from audiodev.sample_out import AudioOut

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

    ``frames`` counts presented game frames. It stays at zero while the controls card is open.

    Args:
        namespace (dict): The script's globals. Missing built-in names are added to it.
        base (str): The folder holding ``images/``, ``sounds/``, ``music/`` and ``fonts/``.
        display (displaydev.DisplayDriver | None): Where to show it. If omitted, the board's
            ``board_config.display_drv``, or a desktop window of the game's own size.
        events (callable | None): Returns a list of ``inputevents`` or None. If omitted,
            the display's ``get_events``, or else the board's ``touch_read`` as the left
            mouse button.
        touch (bool): Treat touches as the arrows and space.
        gamepad (GamepadMap | None): Use this map for pad input, or None to disable mapping.
            If omitted, each game gets its own default map. Read the map in use as ``gamepad``.
        source (str | None): The script's text, to read its ``def`` lines.
        fps (int): Frames a second to aim for.
        fixed60 (bool | None): Run the game's logic in 1/60 second steps, as many as the time since
            the last frame allows (at most 15 after a stall), and draw once. None, the default,
            does so when the script's ``update`` takes no argument, so it counts its motion in
            60 Hz steps. A slow ``update`` gets fewer steps, so the game slows down instead
            of spending the whole frame catching up.
        audio_out (callable | None): Open an AudioOut for the format gamekit requests.
            By default, gamekit chooses the output.
        size (tuple | str | None): Supply initial ``WIDTH`` and ``HEIGHT`` before the script runs.
            Pass ``(width, height)`` to set them or ``"display"`` to read them from the display.
            The script's own dimensions take precedence. None uses the usual script sizing.
    """
    ns: Incomplete
    base: Incomplete
    display: Incomplete
    events: Incomplete
    touch: Incomplete
    gamepad: GamepadMap | None
    fps: Incomplete
    fixed60: Incomplete
    table: Incomplete
    running: bool
    started: bool
    canvas: Incomplete
    frames: int
    loop: bool
    limit: Incomplete
    def __init__(self, namespace, base: str = '.', display=None, events=None, touch: bool = False,
                 source=None, fps: int = 60, reset: bool = True, fixed60: bool | None = None, *,
                 gamepad: GamepadMap | None = ...,
                 audio_out: Callable[[AudioFormat], AudioOut] | None = None,
                 size: tuple[int, int] | Literal["display"] | None = None) -> None: ...
    @property
    def audio_error(self) -> Exception | None:
        """The exception that kept audio from opening, or None."""
    def start(self) -> None:
        """Read ``WIDTH``, ``HEIGHT``, ``TITLE`` and optional ``CONTROLS``, then open the display."""
    def handle_event(self, e) -> None:
        """Update input state and call the hook for one ``inputevents`` event."""
    def poll_events(self) -> None:
        """Handle every event waiting."""
    def update(self, dt) -> None:
        """Run one frame of game logic: input, timers, animation, then the script's ``update``."""
    def draw(self) -> None:
        """Present the controls card once, or draw and count one game frame."""
    def present(self) -> None:
        """Send the canvas to the display."""
    def step(self, dt=...) -> None:
        """Advance the game once when the host owns the loop.

        The first step shows the controls card if present. Later steps poll for dismissal.
        The dismissal step draws the first game frame, and game logic starts on the next step.
        The host decides when to stop stepping, regardless of the automatic loop's frame limit.
        """
    def close(self) -> None:
        """Finish the game, release its audio and clear its drawing and resource caches.

        You can call this before starting the game or after it has already ended.
        Any display supplied by the caller or board stays open. A desktop window
        opened by gamekit closes.
        """
    def go(self):
        """What ``pgzrun.go()`` does: run the loop, or just open the display if ``run`` was told not to loop."""
    def mainloop(self, frames=None):
        """Run until the window closes, ``exit()`` is called or the game frame limit is reached.

        An open controls card waits for an input or quit event. The game starts
        immediately if it has no event source.

        In a browser page this returns at once: the page keeps the thread, and the game draws one
        frame at a time from its timer until it ends. Check ``running`` to see whether it has.
        """

def go():
    """Start the loop for the running game, or for the ``__main__`` script if none is running."""
def run(target, display=None, events=None, touch: bool = False, base=None, fps: int = 60, frames=None,
        pygame=None, start_loop: bool = True, fixed60: bool | None = None, *,
        gamepad: GamepadMap | None = ...,
        audio_out: Callable[[AudioFormat], AudioOut] | None = None,
        size: tuple[int, int] | Literal["display"] | None = None):
    """Run a Pygame Zero script.

    A script's optional ``CONTROLS`` list of ``(control, action)`` string pairs
    is shown on its first frame and dismissed by a key or pad button press, click or tap.
    The game skips the card if neither ``events`` nor the display supplies an
    event callback. In headless tests with an event source, supply a dismissal
    or quit event to end the wait.

    Args:
        target (str | module | dict): A path to the script, a module, or a namespace dict.
        display (displaydev.DisplayDriver | None): Where to show it. If omitted, the board's
            display or a desktop window.
        events (callable | None): Returns a list of ``inputevents`` or None. If omitted,
            the display's ``get_events``, or else the board's ``touch_read`` as the left
            mouse button.
        touch (bool): Treat touches as the arrows and space.
        gamepad (GamepadMap | None): Use this map for pad input, or None to disable mapping.
            Omit it to use the default bindings.
        base (str | None): Folder holding ``images/`` and friends, the script's folder if omitted.
        fps (int): Frames a second to aim for.
        frames (int | None): Stop the automatic loop after this many game frames.
        pygame (module | None): A module to offer scripts as ``import pygame``, for a desktop
            where the real pygame would get in the way.
        start_loop (bool): False returns the `Game` before its first frame, so a host can step it.
        fixed60 (bool | None): True runs the logic in 1/60 second steps, catching up after a slow
            frame; False runs `update` once a frame. None, the default, chooses 60 Hz steps when
            `update` takes no argument, so games written for Pygame Zero's 60 frames a second keep
            their speed when the board draws fewer, and once a frame when it takes `dt`.
        audio_out (callable | None): Open an AudioOut for the format gamekit requests.
            By default, gamekit chooses the output.
        size (tuple | str | None): Supply initial ``WIDTH`` and ``HEIGHT`` before the script runs.
            Pass ``(width, height)`` to set them or ``"display"`` to read them from the display.
            The script's own dimensions take precedence. None uses the usual script sizing.

    Returns:
        (Game): The game, after its loop ends (or before it begins, with ``start_loop=False``).
    """
