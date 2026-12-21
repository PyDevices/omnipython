# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
from _typeshed import Incomplete

def linear(n): ...
def accelerate(n): ...
def decelerate(n): ...
def accel_decel(n): ...
def in_elastic(n): ...
def out_elastic(n): ...
def in_out_elastic(n): ...
def bounce_end(n): ...
def bounce_start(n): ...
def bounce_start_end(n): ...

TWEENS: Incomplete

class Animation:
    """One running animation. `animate` makes these; you can `stop` one.

    Attributes:
        running (bool): True until it finishes or is stopped.
    """
    owner: Incomplete
    obj: Incomplete
    tween: Incomplete
    duration: Incomplete
    on_finished: Incomplete
    elapsed: float
    running: bool
    targets: Incomplete
    def __init__(self, owner, obj, tween, duration, on_finished, targets) -> None: ...
    def update(self, dt) -> None:
        """Move on by ``dt`` seconds."""
    def stop(self, complete: bool = False) -> None:
        """Stop moving. With ``complete=True``, jump to the end values first."""

class Animator:
    """Starts and steps animations. A game uses the ready-made ``animate``.

    Example::

        animate(alien, pos=(400, 300), duration=2, tween="bounce_end",
                on_finished=lambda: print("landed"))
    """
    def __init__(self) -> None: ...
    def __call__(self, object, tween: str = 'linear', duration: int = 1, on_finished=None, **targets): ...
    def tick(self, dt) -> None:
        """Step every running animation by ``dt`` seconds."""
    def clear(self) -> None:
        """Stop everything."""

animate: Incomplete
