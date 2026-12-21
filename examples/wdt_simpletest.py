# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Feed the watchdog timer.

Starts the hardware watchdog with a five-second timeout and feeds it once a
second. Success looks like a steady stream of "Watchdog fed" lines without the
board resetting.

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
