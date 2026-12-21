# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Find devices on a 1-Wire bus.

Scans a 1-Wire bus on one GPIO pin and prints the 8-byte ROM address of every
device that responds. Success looks like one ROM line per attached device, or
no lines on an empty bus.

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
