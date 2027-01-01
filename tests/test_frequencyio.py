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


def _make_singleton_counter():
    """Per-unit singleton Counter matching ESP32's ports/esp32/modules/machine.py."""

    class _Counter:
        _instances = {}

        def __new__(cls, unit, *args, **kwargs):
            inst = cls._instances.get(unit)
            if inst is None:
                inst = object.__new__(cls)
                cls._instances[unit] = inst
            return inst

        def __init__(self, unit, *args, **kwargs):
            self.unit = unit
            if not hasattr(self, "_active"):
                self._active = True
            elif not (args or kwargs):
                return
            if not args:
                raise TypeError("missing src pin")
            self.pin = args[0]
            self.count = 0
            self.released = False

        def value(self, value=None):
            if not hasattr(self, "_active"):
                raise RuntimeError("not initialised")
            if value is None:
                return 12
            self.count = value
            return 0

        def deinit(self):
            if hasattr(self, "_active"):
                del self._active
            self.released = True

    return _Counter


def _load(counter=True, time_pulse_us=None):
    pulse_fn = time_pulse_us or (lambda pin, level, timeout: 500)
    machine = types.SimpleNamespace(Pin=_Pin, time_pulse_us=pulse_fn)
    if counter:
        machine.Counter = _make_singleton_counter()
    ticks = iter(range(1000000))
    clock = types.SimpleNamespace(ticks_us=lambda: next(ticks), ticks_diff=lambda a, b: a - b)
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

    def test_counter_window_starts_mid_millisecond(self):
        module = _load()
        now = [500]
        reset = [0]

        def ticks_us():
            current = now[0]
            now[0] += 1
            return current

        module.time = types.SimpleNamespace(
            ticks_us=ticks_us,
            ticks_ms=lambda: ticks_us() // 1000,
            ticks_diff=lambda a, b: a - b,
        )
        with module.FrequencyIn(5, 10) as signal:
            def value(count=None):
                if count is not None:
                    reset[0] = now[0]
                    return 0
                return (now[0] - reset[0]) // 1000

            signal._counter.value = value
            self.assertEqual(signal.value, 1000)

    def test_counter_skips_user_owned_unit_and_allocates_distinct_units(self):
        module = _load()
        with patch.object(module.sys, "platform", "esp32"):
            user_pin = _Pin(7)
            user_counter = module.machine.Counter(0, user_pin)
            first = module.FrequencyIn(5, 10)
            second = module.FrequencyIn(6, 10)
            self.assertEqual(first._unit, 1)
            self.assertEqual(second._unit, 2)
            self.assertIs(user_counter.pin, user_pin)
            first.deinit()
            self.assertEqual(user_counter.value(), 12)
            self.assertEqual(second.value, 1200)
            third = module.FrequencyIn(8, 10)
            self.assertEqual(third._unit, 1)
            second.deinit()
            third.deinit()
            user_counter.deinit()

    def test_mimxrt_counter_claims_unit_without_pinless_probe(self):
        pinless_calls = []

        class _MimxrtCounter:
            def __init__(self, unit, *args, **kwargs):
                if not args:
                    pinless_calls.append(unit)
                    raise ValueError("missing input pin")
                self.unit = unit
                self.pin = args[0]
                self.released = False

            def value(self, value=None):
                return 12 if value is None else 0

            def deinit(self):
                self.released = True

        module = _load()
        module.machine.Counter = _MimxrtCounter
        with patch.object(module.sys, "platform", "mimxrt"):
            first = module.FrequencyIn(5, 10)
            second = module.FrequencyIn(6, 10)
            self.assertEqual(pinless_calls, [])
            self.assertEqual(first._unit, 0)
            self.assertEqual(second._unit, 1)
            self.assertEqual(first.value, 1200)
            first.deinit()
            second.deinit()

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
