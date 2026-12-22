# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Run a Pygame Zero script with gamekit-compat.

With gamekit-compat installed, a script written for Pygame Zero starts with
`import pgzrun` and ends with `pgzrun.go()`, and runs unchanged. This one
needs no pictures or sounds. Close the window, or press Ctrl+C, to stop it.

Needs: gamekit and gamekit-compat, on a board with a framebuffer screen or a
desktop.

Run it:
    micropython gamekit_compat_simpletest.py
"""

import pgzrun

WIDTH = 320
HEIGHT = 240

box = Rect(20, 100, 40, 40)  # noqa: F821


def draw():
    screen.fill("black")  # noqa: F821
    screen.draw.filled_rect(box, "orange")  # noqa: F821


def update(dt):
    box.x += 60 * dt
    if box.left > WIDTH:
        box.right = 0


pgzrun.go()
