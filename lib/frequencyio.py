# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Measure input frequency on MicroPython."""

import sys

if sys.implementation.name == "circuitpython":
    raise ImportError("no frequencyio: this CircuitPython build has no native frequencyio module")

import machine
import time

_MAX_COUNTER_UNITS = 8
_USED_UNITS = set()


class FrequencyIn:
    """Measure frequency in hertz over a capture period in milliseconds.

    On ESP32, free ``machine.Counter`` units are probed so user-owned counters
    are not disturbed. On ports such as ``mimxrt`` where ``machine.Counter``
    always reconfigures a unit on construction, ``FrequencyIn`` claims units
    from 0 upward directly; avoid combining it with manual ``machine.Counter``
    or ``machine.Encoder`` instances on those low unit numbers.

    Args:
        pin: GPIO number or ``machine.Pin`` to measure.
        capture_period: Sampling window in milliseconds (1 to 500).
    """

    def __init__(self, pin, capture_period=10):
        self._deinitialized = False
        self._paused = False
        self._unit = None
        self._counter = None
        self.capture_period = capture_period
        self._pin = pin if isinstance(pin, machine.Pin) else machine.Pin(pin)
        if hasattr(machine, "Counter"):
            probe_units = sys.platform == "esp32"
            for unit in range(_MAX_COUNTER_UNITS):
                if unit in _USED_UNITS:
                    continue
                if probe_units:
                    try:
                        # On ESP32, machine.Counter(unit) returns the active
                        # singleton when in use and raises TypeError when free.
                        machine.Counter(unit)
                    except TypeError:
                        pass
                    except (ValueError, OSError):
                        continue
                    else:
                        continue
                try:
                    self._counter = machine.Counter(unit, self._pin)
                except (ValueError, OSError):
                    continue
                self._unit = unit
                _USED_UNITS.add(unit)
                break
            else:
                raise ValueError("no free machine.Counter unit available")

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
        if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= 500:
            raise ValueError("capture_period must be an integer from 1 to 500")
        self._capture_period = value

    @property
    def value(self):
        self._check()
        if self._paused:
            return 0
        if self._counter is not None:
            self._counter.value(0)
            start = time.ticks_us()
            elapsed = 0
            while elapsed < self._capture_period * 1000:
                elapsed = time.ticks_diff(time.ticks_us(), start)
            count = self._counter.value()
            elapsed = time.ticks_diff(time.ticks_us(), start)
            return int(round(count * 1000000 / elapsed))
        timeout = self._capture_period * 1000
        # Sync to a falling edge first so the measured low and high pulses are complete.
        if machine.time_pulse_us(self._pin, 1, timeout) < 0:
            return 0
        low = machine.time_pulse_us(self._pin, 0, timeout)
        if low < 0:
            return 0
        high = machine.time_pulse_us(self._pin, 1, timeout)
        if high < 0 or high + low == 0:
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
                self._counter = None
            if self._unit is not None:
                _USED_UNITS.discard(self._unit)
                self._unit = None
            self._deinitialized = True

    def __enter__(self):
        self._check()
        return self

    def __exit__(self, *args):
        self.deinit()
