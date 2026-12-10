# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Turn the screen to whichever way up the board is held.

Reads the board's accelerometer a few times a second and hands each reading
to an Orientation. When you turn the board and hold it still, it prints the
new rotation and turns the display to match. A knock, or the board lying
flat, changes nothing.

Needs: a board whose board_config has a display and an accelerometer
peripheral, such as the ESP32-P4X-EYE or the Waveshare ESP32-S31 4.3C.

Run it:

    mpremote run orientation_simpletest.py

Tested on: ESP32-P4X-EYE on OmniPython firmware v1.30.0-preview.322, with its
QMA6100P accelerometer, standing upright: it read rotation 0.
"""

import time

import board_config
import board_peripherals
from omnipython.orientation import Orientation

# Change these to match your setup.
SECONDS = 30  # how long to watch
INTERVAL_MS = 250  # time between readings

display = board_config.display_drv
accelerometer = board_peripherals.accelerometer()
turn = Orientation(rotation=display.rotation)
print("Turn the board, and hold it still for a moment.")

# Read the accelerometer, and turn the display when the rotation changes.
for _ in range(SECONDS * 1000 // INTERVAL_MS):
    rotation = turn.update(*accelerometer.acceleration)
    if rotation is not None:
        print("Rotation", rotation)
        display.rotation = rotation
    time.sleep_ms(INTERVAL_MS)
