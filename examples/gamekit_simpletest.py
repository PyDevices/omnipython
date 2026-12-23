# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Bounce a ball around the screen with gamekit.

gamekit follows Pygame Zero's shape: write draw() and update(), and the
names a game uses (screen, Rect, keyboard) are there without an import.
Dismiss the controls card to see an orange ball bounce under a white "gamekit"
label, with no picture or sound files needed. The example runs for about
five seconds, including the time spent on the card.

Needs: a board with a framebuffer screen, or a desktop.

Run it:
    micropython gamekit_simpletest.py

Tested on: Unix MicroPython v1.30.0-preview.395 and CircuitPython 11.0.0
on Linux with dummy SDL.
"""

import gamekit

# Change these to match your setup.
WIDTH = 320
HEIGHT = 240
TITLE = "Bouncing ball"
CONTROLS = [("Escape", "Quit")]

# Start the ball in the middle of the screen with a steady diagonal speed.
ball = [160, 120]
speed = [90, 70]


# Redraw the background, the ball, and the title label each frame.
def draw():
    screen.fill("navy")  # noqa: F821
    screen.draw.filled_circle(ball, 12, "orange")  # noqa: F821
    screen.draw.text("gamekit", midtop=(160, 8), fontsize=18, color="white")  # noqa: F821


# Advance the ball each frame and reverse its speed whenever it hits an edge.
def update(dt):
    for i, limit in enumerate((WIDTH, HEIGHT)):
        ball[i] += speed[i] * dt
        if not 12 < ball[i] < limit - 12:
            speed[i] = -speed[i]


# Let the player quit the demo early.
def on_key_down(key):
    if key == gamekit.keys.ESCAPE:
        gamekit.exit()


# Run the loop for 300 frames (about five seconds at 60 FPS) and then exit.
gamekit.run(globals(), frames=300)
