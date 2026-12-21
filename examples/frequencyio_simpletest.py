# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Measure a digital signal frequency.

Measures the frequency of a digital square wave on one GPIO pin and prints the
rate in hertz. Success looks like a reading matching the applied signal, or
0 Hz on a quiet pin.

Needs: Connect a pulse source to a supported GPIO input.

Run it:

    mpremote run frequencyio_simpletest.py

Tested on: Unexpected Maker FeatherS3 (MicroPython) and Adafruit Qualia S3 RGB666 (CircuitPython 11.0.0).
"""

import sys
import frequencyio

# Change these to match your setup.
PIN = 10

# Select a pin for the current interpreter.
if sys.implementation.name == "circuitpython":
    import microcontroller
    pin = getattr(microcontroller.pin, "GPIO%d" % PIN, None)
    if pin is None:
        pin = getattr(microcontroller.pin, "GP%d" % PIN)
else:
    from machine import Pin
    pin = Pin(PIN)

# Print the measured frequency.
with frequencyio.FrequencyIn(pin) as frequency:
    print("Frequency: %d Hz" % frequency.value)
