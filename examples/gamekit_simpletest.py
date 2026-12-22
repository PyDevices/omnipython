# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Bounce a ball around the screen with gamekit.

gamekit follows Pygame Zero's shape: write draw() and update(), and the
names a game uses (screen, Rect, keyboard) are there without an import.
This one needs no pictures or sounds, so it runs from this one file. It
stops after five seconds.

Needs: a board with a framebuffer screen, or a desktop.

Run it:
    micropython gamekit_simpletest.py
"""

import gamekit

WIDTH = 320
HEIGHT = 240

ball = [160, 120]
speed = [90, 70]


def draw():
    screen.fill("navy")  # noqa: F821
    screen.draw.filled_circle(ball, 12, "orange")  # noqa: F821
    screen.draw.text("gamekit", midtop=(160, 8), fontsize=18, color="white")  # noqa: F821


def update(dt):
    for i, limit in enumerate((WIDTH, HEIGHT)):
        ball[i] += speed[i] * dt
        if not 12 < ball[i] < limit - 12:
            speed[i] = -speed[i]


gamekit.run(globals(), frames=300)
