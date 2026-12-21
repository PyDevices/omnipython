# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Read a capacitive touch pin.

Reads one raw capacitive touch value from a touch-capable GPIO pin and prints
it. Success looks like a positive integer that changes when you touch the pad.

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
