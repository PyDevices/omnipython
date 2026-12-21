# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""`animate`: move numbers on an object from where they are to where you want them."""

import math


def linear(n):
    return n


def accelerate(n):
    return n * n


def decelerate(n):
    return 1 - (1 - n) ** 2


def accel_decel(n):
    return (math.cos((n + 1) * math.pi) / 2.0) + 0.5


def in_elastic(n):
    return 1 - out_elastic(1 - n)


def out_elastic(n):
    if n == 0 or n == 1:
        return float(n)
    period = 0.3
    return 2 ** (-10 * n) * math.sin((n - period / 4) * (2 * math.pi) / period) + 1


def in_out_elastic(n):
    if n < 0.5:
        return in_elastic(n * 2) / 2
    return out_elastic(n * 2 - 1) / 2 + 0.5


def bounce_end(n):
    if n < 1 / 2.75:
        return 7.5625 * n * n
    if n < 2 / 2.75:
        n -= 1.5 / 2.75
        return 7.5625 * n * n + 0.75
    if n < 2.5 / 2.75:
        n -= 2.25 / 2.75
        return 7.5625 * n * n + 0.9375
    n -= 2.625 / 2.75
    return 7.5625 * n * n + 0.984375


def bounce_start(n):
    return 1 - bounce_end(1 - n)


def bounce_start_end(n):
    if n < 0.5:
        return bounce_start(n * 2) / 2
    return bounce_end(n * 2 - 1) / 2 + 0.5


TWEENS = {
    "linear": linear,
    "accelerate": accelerate,
    "decelerate": decelerate,
    "accel_decel": accel_decel,
    "in_elastic": in_elastic,
    "out_elastic": out_elastic,
    "in_out_elastic": in_out_elastic,
    "bounce_start": bounce_start,
    "bounce_end": bounce_end,
    "bounce_start_end": bounce_start_end,
}


def _mix(a, b, t):
    if isinstance(a, tuple):
        return tuple([x + (y - x) * t for x, y in zip(a, b)])
    if isinstance(a, list):
        return [x + (y - x) * t for x, y in zip(a, b)]
    return a + (b - a) * t


class Animation:
    """One running animation. `animate` makes these; you can `stop` one.

    Attributes:
        running (bool): True until it finishes or is stopped.
    """

    def __init__(self, owner, obj, tween, duration, on_finished, targets):
        self.owner = owner
        self.obj = obj
        self.tween = TWEENS[tween] if isinstance(tween, str) else tween
        self.duration = float(duration)
        self.on_finished = on_finished
        self.elapsed = 0.0
        self.running = True
        self.targets = {}
        for name, end in targets.items():
            start = getattr(obj, name)
            self.targets[name] = (start, end)

    def update(self, dt):
        """Move on by ``dt`` seconds."""
        self.elapsed += dt
        done = self.duration <= 0 or self.elapsed >= self.duration
        t = 1.0 if done else self.tween(self.elapsed / self.duration)
        for name, (start, end) in self.targets.items():
            setattr(self.obj, name, end if done else _mix(start, end, t))
        if done:
            self.running = False
            if self in self.owner._running:
                self.owner._running.remove(self)
            if self.on_finished is not None:
                self.on_finished()

    def stop(self, complete=False):
        """Stop moving. With ``complete=True``, jump to the end values first."""
        if not self.running:
            return
        self.running = False
        if self in self.owner._running:
            self.owner._running.remove(self)
        if complete:
            for name, (_, end) in self.targets.items():
                setattr(self.obj, name, end)


class Animator:
    """Starts and steps animations. A game uses the ready-made ``animate``.

    Example::

        animate(alien, pos=(400, 300), duration=2, tween="bounce_end",
                on_finished=lambda: print("landed"))
    """

    def __init__(self):
        self._running = []

    def __call__(self, object, tween="linear", duration=1, on_finished=None, **targets):
        for other in list(self._running):
            if other.obj is object and any(name in other.targets for name in targets):
                for name in targets:
                    other.targets.pop(name, None)
                if not other.targets:
                    other.running = False
                    self._running.remove(other)
        anim = Animation(self, object, tween, duration, on_finished, targets)
        self._running.append(anim)
        return anim

    def tick(self, dt):
        """Step every running animation by ``dt`` seconds."""
        for anim in list(self._running):
            anim.update(dt)

    def clear(self):
        """Stop everything."""
        for anim in self._running:
            anim.running = False
        self._running = []


animate = Animator()
