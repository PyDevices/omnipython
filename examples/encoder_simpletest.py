# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Read a rotary encoder.

Opens a quadrature encoder on two GPIO pins and prints the position whenever
the shaft moves for five seconds. Success looks like the printed integer
increasing in one direction and decreasing in the other.

Needs: a board with a rotary encoder on two GPIO pins, plus the machine
compatibility driver on CircuitPython.

Run it:

    mpremote run encoder_simpletest.py

Tested on: LILYGO T-Embed S3 (MicroPython) and Adafruit Qualia S3 RGB666 (CircuitPython 11.0.0).
"""

import time

from machine import Encoder, Pin

# Change these to match your setup.
PHASE_A = 10
PHASE_B = 11
DURATION = 5  # seconds to watch for turns

# Watch the encoder position and print each change.
encoder = Encoder(0, Pin(PHASE_A), Pin(PHASE_B))
try:
    last = encoder.value()
    print("Position: %d" % last)
    for _ in range(DURATION * 10):
        time.sleep(0.1)
        current = encoder.value()
        if current != last:
            print("Position: %d" % current)
            last = current
finally:
    encoder.deinit()
