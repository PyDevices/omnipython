# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
from _typeshed import Incomplete

class Clock:
    """Runs callbacks after a delay. A game uses the ready-made ``clock``.

    The game loop calls `tick` on every update with the seconds that passed.
    """
    each_tick: Incomplete
    def __init__(self) -> None: ...
    def schedule(self, callback, delay) -> None:
        """Call ``callback()`` once, ``delay`` seconds from now."""
    def schedule_unique(self, callback, delay) -> None:
        """Like `schedule`, but cancel any call already waiting for the same callback."""
    def schedule_interval(self, callback, delay) -> None:
        """Call ``callback()`` every ``delay`` seconds until it is unscheduled."""
    def unschedule(self, callback) -> None:
        """Cancel every pending call of ``callback``."""
    def tick(self, dt) -> None:
        """Move time on by ``dt`` seconds and run what has come due."""
    def clear(self) -> None:
        """Forget every pending call."""

clock: Incomplete
