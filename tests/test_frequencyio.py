# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Test frequency measurements with simulated hardware."""

import importlib.util
from pathlib import Path
import sys
import types
from unittest.mock import patch

import pytest


class Pin:
    def __init__(self, number):
        self.number = number


class Counter:
    def __init__(self, unit, pin):
        self.count = 0
        self.released = False
    def value(self, value=None):
        if value is None:
            return 12
        self.count = value
    def deinit(self):
        self.released = True


def load(counter=True):
    machine = types.SimpleNamespace(Pin=Pin, time_pulse_us=lambda pin, level, timeout: 500)
    if counter:
        machine.Counter = Counter
    ticks = iter(range(1000))
    clock = types.SimpleNamespace(ticks_ms=lambda: next(ticks), ticks_diff=lambda a, b: a - b)
    spec = importlib.util.spec_from_file_location("frequencyio_test", Path(__file__).resolve().parents[1] / "lib/frequencyio.py")
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {"machine": machine, "time": clock}):
        spec.loader.exec_module(module)
    return module


def test_counter_sampling_and_lifecycle():
    module = load()
    signal = module.FrequencyIn(5, 10)
    assert signal.value == 1200
    signal.pause()
    assert signal.value == 0
    signal.resume()
    signal.clear()
    counter = signal._counter
    signal.deinit()
    assert counter.released
    with pytest.raises(ValueError):
        signal.value
    with pytest.raises(ValueError):
        signal.capture_period = 10


def test_pulse_fallback_and_period_validation():
    module = load(False)
    with module.FrequencyIn(5) as signal:
        assert signal.value == 1000
        module.machine.time_pulse_us = lambda *args: -1
        assert signal.value == 0
        with pytest.raises(ValueError):
            signal.capture_period = 501
