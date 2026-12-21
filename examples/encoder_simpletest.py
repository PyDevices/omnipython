# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Read a rotary encoder.

This example prints the result of a small I/O operation.

Needs: Connect a quadrature encoder to two GPIO pins.

Run it:

    mpremote run encoder_simpletest.py

Tested on: LILYGO T-Embed S3 (MicroPython) and Adafruit Qualia S3 RGB666 (CircuitPython 11.0.0).
"""

from machine import Encoder, Pin

# Change these to match your setup.
PHASE_A = 10
PHASE_B = 11

# Read the position after turning the encoder.
encoder = Encoder(0, Pin(PHASE_A), Pin(PHASE_B))
try:
    print("Position: %d" % encoder.value())
finally:
    encoder.deinit()
