# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""A board config's sleep() leaves no pin wake armed when it raises.

``esp32.wake_on_touch`` and ``wake_on_ulp`` raise ``ValueError("no resources")``
while a gpio or ext0 wake is set (modesp32.c), so a sleep that failed with its
wake still armed made the program's next touch or ULP wake fail, and let a
later sleep wake on that pin. The fake chip here refuses the way the C does.
"""

import collections
import importlib.util
from pathlib import Path
import sys
import unittest
from unittest import mock

_TESTS = Path(__file__).resolve().parent
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))
import _env  # noqa: E402

SPI = Path(_env.ROOT) / "board_configs" / "busdisplay" / "spi"
TIMER_WAKE = 4


class Chip:
    """esp32 with modesp32.c's refusals; ``armed`` is what the next sleep would wake on."""

    WAKEUP_ALL_LOW = 0

    def __init__(self):
        self.armed = {"gpio": False, "ext0": False, "ext1": False, "touch": False}

    def wake_on_gpio(self, pins=None, level=True):
        if self.armed["touch"]:
            raise ValueError("no resources")
        self.armed["gpio"] = bool(pins)

    def wake_on_ext0(self, pin=None, level=0):
        if self.armed["touch"]:
            raise ValueError("no resources")
        self.armed["ext0"] = pin is not None

    def wake_on_ext1(self, pins=None, level=0):
        self.armed["ext1"] = bool(pins)

    def wake_on_touch(self, wake):
        if self.armed["ext0"] or self.armed["gpio"]:
            raise ValueError("no resources")
        self.armed["touch"] = bool(wake)

    def gpio_deep_sleep_hold(self, hold):
        pass


class Pin:
    IN = OUT = PULL_UP = 0

    def __init__(self, *args, **kw):
        pass

    def value(self, *args):
        return 1


class Machine:
    TIMER_WAKE = TIMER_WAKE
    Pin = Pin

    def __init__(self, error=None):
        self.error = error
        self.mem32 = collections.defaultdict(int)

    def _sleep(self, ms=None):
        if self.error:
            raise self.error

    lightsleep = deepsleep = _sleep

    def wake_reason(self):
        return TIMER_WAKE


def load(board):
    chip, machine = Chip(), Machine()
    machine.Pin = Pin
    fakes = {k: mock.MagicMock() for k in ("boarddev", "audiodev", "audiodev.i2s_audio")}
    fakes.update(esp32=chip, machine=machine)
    with mock.patch.dict(sys.modules, fakes):
        spec = importlib.util.spec_from_file_location("sleep_" + board.replace("-", "_"), SPI / board / "board_peripherals.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return module, chip, machine


BOARDS = {"t-watch-s3": {"wake": ("touch",)}, "esp32-p4x-eye": {"wake": ("menu", "up")}}
FAILURES = (OSError(-259, "wake line already low"), KeyboardInterrupt(), RuntimeError("deepsleep failed"))


class SleepDisarmTests(unittest.TestCase):
    def run_sleep(self, board, error, deep):
        module, chip, machine = load(board)
        machine.error = error
        with mock.patch.dict(sys.modules, esp32=chip, machine=machine):
            with self.assertRaises(type(error)):
                module._sleep(1000, deep=deep, **BOARDS[board])
        return chip

    def test_a_sleep_that_raises_leaves_nothing_armed(self):
        for board in BOARDS:
            for error in FAILURES:
                for deep in (False, True):
                    with self.subTest(board=board, error=type(error).__name__, deep=deep):
                        chip = self.run_sleep(board, error, deep)
                        self.assertEqual(chip.armed, {"gpio": False, "ext0": False, "ext1": False, "touch": False})
                        chip.wake_on_touch(True)  # the program's own wake is not refused

    def test_a_sleep_that_returns_leaves_nothing_armed_and_says_timer(self):
        for board in BOARDS:
            with self.subTest(board=board):
                module, chip, machine = load(board)
                with mock.patch.dict(sys.modules, esp32=chip, machine=machine):
                    self.assertEqual(module._sleep(1000, **BOARDS[board]), "timer")
                self.assertFalse(any(chip.armed.values()))


if __name__ == "__main__":
    unittest.main()
