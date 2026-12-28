# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""`clock`: call a function later, or over and over."""


class Clock:
    """Runs callbacks after a delay. A game uses the ready-made ``clock``.

    The game loop calls `tick` on every update with the seconds that passed.
    """

    def __init__(self):
        self._events = []
        self.each_tick = []

    def schedule(self, callback, delay):
        """Call ``callback()`` once, ``delay`` seconds from now."""
        self._events.append([float(delay), callback, None])

    def schedule_unique(self, callback, delay):
        """Like `schedule`, but cancel any call already waiting for the same callback."""
        self.unschedule(callback)
        self.schedule(callback, delay)

    def schedule_interval(self, callback, delay):
        """Call ``callback()`` every ``delay`` seconds until it is unscheduled."""
        self._events.append([float(delay), callback, float(delay)])

    def unschedule(self, callback):
        """Cancel every pending call of ``callback``."""
        self._events = [e for e in self._events if e[1] != callback]

    def tick(self, dt):
        """Move time on by ``dt`` seconds and run what has come due."""
        for fn in list(self.each_tick):
            fn(dt)
        due = []
        for event in self._events:
            event[0] -= dt
        keep = []
        for event in self._events:
            if event[0] <= 0:
                due.append(event)
                if event[2] is not None:
                    event[0] += event[2]
                    keep.append(event)
            else:
                keep.append(event)
        self._events = keep
        for event in due:
            event[1]()

    def clear(self):
        """Forget every pending call."""
        self._events = []
        self.each_tick = []


clock = Clock()
