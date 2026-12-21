# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Measure input frequency on MicroPython."""

import sys

if sys.implementation.name == "circuitpython":
    raise ImportError("no frequencyio: this CircuitPython build has no native frequencyio module")

import machine
import time


class FrequencyIn:
    """Measure frequency in hertz over a capture period in milliseconds."""

    def __init__(self, pin, capture_period=10):
        self._deinitialized = False
        self._paused = False
        self.capture_period = capture_period
        self._pin = pin if isinstance(pin, machine.Pin) else machine.Pin(pin)
        self._counter = machine.Counter(0, self._pin) if hasattr(machine, "Counter") else None

    def _check(self):
        if self._deinitialized:
            raise ValueError("FrequencyIn is deinitialized")

    @property
    def capture_period(self):
        self._check()
        return self._capture_period

    @capture_period.setter
    def capture_period(self, value):
        self._check()
        if not isinstance(value, int) or not 1 <= value <= 500:
            raise ValueError("capture_period must be an integer from 1 to 500")
        self._capture_period = value

    @property
    def value(self):
        self._check()
        if self._paused:
            return 0
        if self._counter is not None:
            self._counter.value(0)
            start = time.ticks_ms()
            elapsed = 0
            while elapsed < self._capture_period:
                elapsed = time.ticks_diff(time.ticks_ms(), start)
            count = self._counter.value()
            return int(round(count * 1000 / elapsed))
        timeout = self._capture_period * 1000
        high = machine.time_pulse_us(self._pin, 1, timeout)
        if high < 0:
            return 0
        low = machine.time_pulse_us(self._pin, 0, timeout)
        if low < 0 or high + low == 0:
            return 0
        return int(round(1000000 / (high + low)))

    def pause(self):
        """Pause measurement."""
        self._check()
        self._paused = True

    def resume(self):
        """Resume measurement."""
        self._check()
        self._paused = False

    def clear(self):
        """Clear the edge counter."""
        self._check()
        if self._counter is not None:
            self._counter.value(0)

    def deinit(self):
        """Release the counter."""
        if not self._deinitialized:
            if self._counter is not None:
                self._counter.deinit()
            self._deinitialized = True

    def __enter__(self):
        self._check()
        return self

    def __exit__(self, *args):
        self.deinit()
