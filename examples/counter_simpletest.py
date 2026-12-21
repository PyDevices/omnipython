# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Count rising edges on a pin.

This example prints the result of a small I/O operation.

Needs: Connect a pulse source to the input pin.

Run it:

    mpremote run counter_simpletest.py

Tested on: Unexpected Maker FeatherS3 (MicroPython) and Adafruit Qualia S3 RGB666 (CircuitPython 11.0.0).
"""

from machine import Counter, Pin

# Change these to match your setup.
PIN = 10

# Read the number of rising edges.
counter = Counter(0, Pin(PIN))
try:
    print("Edges: %d" % counter.value())
finally:
    counter.deinit()
