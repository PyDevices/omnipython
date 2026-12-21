# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Find devices on a 1-Wire bus.

This example prints the result of a small I/O operation.

Needs: Connect 1-Wire devices and a pull-up resistor to the GPIO pin.

Run it:

    mpremote run onewire_simpletest.py

Tested on: Waveshare ESP32-P4-WIFI6-KIT-A (MicroPython) and Adafruit Qualia S3 RGB666 (CircuitPython 11.0.0).
"""

from machine import Pin
from onewire import OneWire

# Change these to match your setup.
PIN = 10

# Print the ROM address of each device.
bus = OneWire(Pin(PIN))
try:
    for rom in bus.scan():
        print("ROM:", rom)
finally:
    if hasattr(bus, "deinit"):
        bus.deinit()
