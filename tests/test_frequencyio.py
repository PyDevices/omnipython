# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Test frequency measurements with simulated hardware."""

import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch


class _Pin:
    def __init__(self, number):
        self.number = number


class _Counter:
    def __init__(self, unit, pin):
        self.unit = unit
        self.pin = pin
        self.count = 0
        self.released = False

    def value(self, value=None):
        if value is None:
            return 12
        self.count = value
        return 0

    def deinit(self):
        self.released = True


def _load(counter=True, time_pulse_us=None):
    pulse_fn = time_pulse_us or (lambda pin, level, timeout: 500)
    machine = types.SimpleNamespace(Pin=_Pin, time_pulse_us=pulse_fn)
    if counter:
        machine.Counter = _Counter
    ticks = iter(range(1000))
    clock = types.SimpleNamespace(ticks_ms=lambda: next(ticks), ticks_diff=lambda a, b: a - b)
    spec = importlib.util.spec_from_file_location("frequencyio_test", Path(__file__).resolve().parents[1] / "lib/frequencyio.py")
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {"machine": machine, "time": clock}):
        spec.loader.exec_module(module)
    return module


class FrequencyInTest(unittest.TestCase):
    def test_counter_sampling_and_lifecycle(self):
        module = _load()
        signal = module.FrequencyIn(5, 10)
        self.assertEqual(signal.value, 1200)
        signal.pause()
        self.assertEqual(signal.value, 0)
        signal.resume()
        signal.clear()
        counter = signal._counter
        signal.deinit()
        self.assertTrue(counter.released)
        with self.assertRaises(ValueError):
            _ = signal.value
        with self.assertRaises(ValueError):
            signal.capture_period = 10

    def test_counter_allocates_distinct_units_and_releases(self):
        module = _load()
        first = module.FrequencyIn(5, 10)
        second = module.FrequencyIn(6, 10)
        self.assertEqual(first._unit, 0)
        self.assertEqual(second._unit, 1)
        second.deinit()
        self.assertFalse(first._counter.released)
        self.assertEqual(first.value, 1200)
        third = module.FrequencyIn(7, 10)
        self.assertEqual(third._unit, 1)
        first.deinit()
        third.deinit()

    def test_pulse_fallback_syncs_to_edge_across_phases(self):
        # Simulate a 1000 Hz square wave (500 us high, 500 us low) starting at
        # various phase offsets, matching extmod/machine_pulse.c behavior.
        period = 1000
        half = 500
        for start_phase in (0, 50, 250, 490, 500, 750, 990):
            t = [start_phase]

            def sim_pulse(pin, level, timeout):
                now = t[0]
                in_high = (now % period) < half
                if (level == 1 and in_high) or (level == 0 and not in_high):
                    rem = half - (now % half)
                    t[0] = now + rem
                    return rem
                wait = half - (now % half)
                t[0] = now + wait + half
                return half

            module = _load(counter=False, time_pulse_us=sim_pulse)
            with module.FrequencyIn(5) as signal:
                self.assertEqual(signal.value, 1000, f"phase={start_phase}")

    def test_pulse_fallback_timeout_and_period_validation(self):
        module = _load(counter=False)
        with module.FrequencyIn(5) as signal:
            self.assertEqual(signal.value, 1000)
            module.machine.time_pulse_us = lambda *args: -1
            self.assertEqual(signal.value, 0)
            with self.assertRaises(ValueError):
                signal.capture_period = 501
            with self.assertRaises(ValueError):
                signal.capture_period = True


if __name__ == "__main__":
    unittest.main()
