# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""The AW9364 driver reaches each level by counting pulses on EN.

The chip comes on at full with EN's first rise and steps down one level with
each rise after that, wrapping from level 1 back to full; EN held low for
over 2.5 ms turns it off. A stand-in pin records EN's edges and a model of
the chip follows them, so each test checks the level the chip would show.
FBDisplay's ``backlight`` hook is checked here too, as the T-RGB uses it.
"""

import importlib
from pathlib import Path
import sys
import types
import unittest
from unittest import mock

_TESTS = Path(__file__).resolve().parent
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))
import _env  # noqa: E402, F401
from _support import FakeFrameBuffer, quiet  # noqa: E402

_ROOT = _TESTS.parent
sys.path.insert(0, str(_ROOT / "drivers" / "led"))


class _Chip:
    """What an AW9364 does with the edges on its EN pin."""

    def __init__(self):
        self.en = 0
        self.level = 0  # 0 off, else 1..16
        self.irq_off = False
        self.pulses_with_irq = 0

    def edge(self, v):
        if v == self.en:
            return
        self.en = v
        if v:
            if self.level == 0:
                self.level = 16
            else:
                self.level = 16 if self.level == 1 else self.level - 1
                if not self.irq_off:
                    self.pulses_with_irq += 1

    def held_low(self, ms):
        if self.en == 0 and ms > 2.5:
            self.level = 0


class _Pin:
    OUT = 1

    def __init__(self, chip):
        self.chip = chip

    def init(self, mode, value=None):
        if value is not None:
            self.chip.edge(value)

    def value(self, v):
        self.chip.edge(int(bool(v)))


def _load(chip):
    machine = types.ModuleType("machine")
    machine.Pin = _Pin

    def disable_irq():
        chip.irq_off = True
        return 1

    def enable_irq(state):
        chip.irq_off = False

    machine.disable_irq = disable_irq
    machine.enable_irq = enable_irq
    time = types.ModuleType("time")
    time.sleep_ms = chip.held_low
    time.sleep_us = lambda us: None
    with mock.patch.dict(sys.modules, {"machine": machine, "time": time}):
        sys.modules.pop("aw9364", None)
        module = importlib.import_module("aw9364")
    module.time = time
    return module


class AW9364Test(unittest.TestCase):
    def setUp(self):
        self.chip = _Chip()
        self.chip.en = 1  # left on at some level by whatever ran before
        self.chip.level = 7
        self.aw9364 = _load(self.chip)
        self.bl = self.aw9364.AW9364(_Pin(self.chip))

    def test_starts_at_full_from_any_level(self):
        self.assertEqual(self.chip.level, 16)

    def test_each_level_up_and_down(self):
        for n in (16, 8, 1, 16, 3, 12, 12, 1, 9):
            self.bl.level(n)
            self.assertEqual(self.chip.level, n)

    def test_off_and_back(self):
        self.bl.level(5)
        self.bl.level(0)
        self.assertEqual(self.chip.level, 0)
        self.bl.level(10)
        self.assertEqual(self.chip.level, 10)

    def test_brightness_fraction(self):
        self.bl(0.5)
        self.assertEqual(self.chip.level, 8)
        self.bl(0.01)  # the lowest step, not off
        self.assertEqual(self.chip.level, 1)
        self.bl(1.0)
        self.assertEqual(self.chip.level, 16)
        self.bl(0)
        self.assertEqual(self.chip.level, 0)

    def test_step_pulses_run_with_interrupts_held(self):
        self.bl.level(2)
        self.bl.level(15)
        self.assertEqual(self.chip.pulses_with_irq, 0)


class FBDisplayBacklightTest(unittest.TestCase):
    def _display(self, **kw):
        from displaydev.fbdisplay import FBDisplay

        with quiet():
            return FBDisplay(FakeFrameBuffer(4, 4), **kw)

    def test_no_backlight_reads_minus_one(self):
        d = self._display()
        self.assertEqual(d.brightness, -1)
        d.brightness = 0.5  # nothing to set, and no error
        self.assertEqual(d.brightness, -1)

    def test_backlight_takes_the_level(self):
        levels = []
        d = self._display(backlight=levels.append)
        self.assertEqual(d.brightness, 1.0)
        d.brightness = 0.25
        d.brightness = 2  # out of range: ignored
        self.assertEqual(levels, [0.25])
        self.assertEqual(d.brightness, 0.25)


if __name__ == "__main__":
    unittest.main()
