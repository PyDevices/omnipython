# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Run a Pygame Zero script with gamekit-compat.

With gamekit-compat installed, a script written for Pygame Zero starts with
`import pgzrun` and ends with `pgzrun.go()`, and runs unchanged. Here an
orange square slides left to right across a black screen and wraps back to
the left edge, with no picture or sound files needed. Close the window, or
press Ctrl+C, to stop it.

Needs: gamekit and gamekit-compat, on a board with a framebuffer screen or a
desktop.

Run it:
    micropython gamekit_compat_simpletest.py

Tested on: the unix port of MicroPython v1.30.0-preview.395 on Linux with
dummy SDL.
"""

import pgzrun

# Change these to match your setup.
WIDTH = 320
HEIGHT = 240

# Place an orange square near the left edge of the screen.
box = Rect(20, 100, 40, 40)  # noqa: F821


# Clear the screen to black and draw the square at its current position.
def draw():
    screen.fill("black")  # noqa: F821
    screen.draw.filled_rect(box, "orange")  # noqa: F821


# Slide the square right each frame and wrap it back to the left edge.
def update(dt):
    box.x += 60 * dt
    if box.left > WIDTH:
        box.right = 0


# Start the Pygame Zero main loop.
pgzrun.go()
