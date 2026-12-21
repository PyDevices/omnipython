# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Read a capacitive touch pin.

This example prints the result of a small I/O operation.

Needs: Connect a touch electrode to a supported GPIO pin.

Run it:

    mpremote run touchpad_simpletest.py

Tested on: Unexpected Maker FeatherS3 (MicroPython).
"""

from machine import Pin, TouchPad

# Change these to match your setup.
PIN = 10

# Read the raw touch measurement.
touch = TouchPad(Pin(PIN))
try:
    print("Touch: %d" % touch.read())
finally:
    if hasattr(touch, "deinit"):
        touch.deinit()
