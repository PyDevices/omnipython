# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Feed the watchdog timer.

This example prints the result of a small I/O operation.

Needs: Use a board with a watchdog; it resets if the program stops feeding it.

Run it:

    mpremote run wdt_simpletest.py

Tested on: Waveshare ESP32-S3-Touch-LCD-4.3 (MicroPython) and Adafruit Qualia S3 RGB666 (CircuitPython 11.0.0).
"""

from machine import WDT
import time

# Change these to match your setup.
TIMEOUT = 5000  # milliseconds

# Feed the watchdog repeatedly.
watchdog = WDT(timeout=TIMEOUT)
while True:
    watchdog.feed()
    print("Watchdog fed")
    time.sleep(1)
