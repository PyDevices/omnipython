# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Count rising edges on a pin.

Opens a hardware edge counter on one GPIO pin, waits one second for incoming
pulses, and prints the total edge count. Success looks like a non-zero count
matching the pulses applied during the window, or 0 on a quiet pin.

Needs: a pulse source connected to a supported GPIO input, plus the machine
compatibility driver on CircuitPython.

Run it:

    mpremote run counter_simpletest.py

Tested on: Unexpected Maker FeatherS3 (MicroPython) and Adafruit Qualia S3 RGB666 (CircuitPython 11.0.0).
"""

import time

from machine import Counter, Pin

# Change these to match your setup.
PIN = 10
WINDOW = 1.0  # seconds to count edges

# Reset the counter, wait for pulses, and print the total.
counter = Counter(0, Pin(PIN))
try:
    counter.value(0)
    time.sleep(WINDOW)
    print("Edges: %d" % counter.value())
finally:
    counter.deinit()
