# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""``lib/alarm.py`` against a fake ``machine`` and ``esp32``, and ``boarddev.pin()``.

The fake chip records every call in order, so a test can say what was set
before a sleep and what was cleared after it. ``deepsleep`` raises ``Slept``,
because the real one never returns.
"""

import importlib
import sys
import types
import unittest
from unittest import mock

import _env  # noqa: F401



def _impl(**kwargs):
    """A ``sys.implementation`` that still lets importlib work."""
    fields = dict(vars(sys.implementation))
    fields.update(kwargs)
    return types.SimpleNamespace(**fields)


TIMER, EXT0, EXT1 = 4, 2, 3
SOFT, DEEPSLEEP = 5, 4


class Slept(Exception):
    """Raised by the fake ``deepsleep``: the board is gone."""


class FakePin:
    levels = {}

    def __init__(self, number, mode=None, pull=None, *, hold=None):
        self.number = number
        self.call = (number, mode, pull, hold)

    IN = 1
    PULL_UP = 2
    PULL_DOWN = 3

    def value(self):
        return FakePin.levels.get(self.number, 1)

    def __repr__(self):
        return "Pin(%d, mode=Pin.IN)" % self.number


class Chip:
    """The fake ``machine`` and ``esp32`` for one test."""

    def __init__(self, esp32=True, reset_cause=SOFT, wake_reason=0, wake_pins=(), rtc=b""):
        self.log = []
        self.pins_made = []
        self.rtc = rtc
        self.wake_reason_value = wake_reason
        self.wake_pins_value = wake_pins
        self.slept_ms = None
        FakePin.levels = {}

        log = self.log
        chip = self

        class Pin(FakePin):
            def __init__(self, *args, **kwargs):
                FakePin.__init__(self, *args, **kwargs)
                chip.pins_made.append(self.call)

        class RTC:
            def memory(self, data=None):
                if data is None:
                    return chip.rtc
                chip.rtc = bytes(data)

        machine = types.ModuleType("machine")
        machine.Pin = Pin
        machine.RTC = RTC
        machine.reset_cause = lambda: reset_cause
        machine.DEEPSLEEP_RESET = DEEPSLEEP

        def lightsleep(*args):
            log.append(("lightsleep",) + args)

        def deepsleep(*args):
            log.append(("deepsleep",) + args)
            raise Slept()

        machine.lightsleep = lightsleep
        machine.deepsleep = deepsleep
        self.machine = machine

        if esp32:
            machine.wake_reason = lambda: chip.wake_reason_value
            machine.wake_pins = lambda: chip.wake_pins_value
            machine.TIMER_WAKE, machine.EXT0_WAKE, machine.EXT1_WAKE = TIMER, EXT0, EXT1
            module = types.ModuleType("esp32")
            module.WAKEUP_ALL_LOW, module.WAKEUP_ANY_HIGH = "all-low", "any-high"

            def recorder(name):
                def record(*args, **kwargs):
                    log.append((name, args, {k: self._pin_numbers(v) for k, v in kwargs.items()}))

                return record

            for name in ("wake_on_touch", "wake_on_gpio", "wake_on_ext0", "wake_on_ext1"):
                setattr(module, name, recorder(name))
            self.esp32 = module
        else:
            self.esp32 = None

    @staticmethod
    def _pin_numbers(value):
        if isinstance(value, tuple):
            return tuple(item.number for item in value)
        return value

    def calls(self, name):
        return [entry for entry in self.log if entry[0] == name]


def load(chip, now=100.0, epoch=1_000_000):
    """Import a fresh ``alarm`` on *chip*, with the clock at *now* and ``time.time()`` at *epoch*."""
    clock = types.ModuleType("time")
    clock.monotonic = lambda: now
    clock.time = lambda: epoch
    modules = {"machine": chip.machine, "time": clock}
    if chip.esp32 is not None:
        modules["esp32"] = chip.esp32
    else:
        modules["esp32"] = None  # an ImportError, as on a port without the module
    with mock.patch.dict(sys.modules, modules):
        sys.modules.pop("alarm", None)
        module = importlib.import_module("alarm")
    sys.modules.pop("alarm", None)
    return module


class ConstructorTests(unittest.TestCase):
    def setUp(self):
        self.alarm = load(Chip())

    def test_a_time_alarm_takes_exactly_one_time(self):
        a = self.alarm
        with self.assertRaises(ValueError):
            a.time.TimeAlarm()
        with self.assertRaises(ValueError):
            a.time.TimeAlarm(monotonic_time=101.0, epoch_time=1_000_001)

    def test_a_time_in_the_past_is_refused(self):
        with self.assertRaisesRegex(ValueError, "past"):
            self.alarm.time.TimeAlarm(monotonic_time=99.0)
        with self.assertRaisesRegex(ValueError, "past"):
            self.alarm.time.TimeAlarm(epoch_time=999_999)

    def test_epoch_time_counts_from_time_time_not_from_the_epoch(self):
        # time.time() is 1_000_000 and the clock is 100.0, so ten seconds on
        # is 110.0 whatever year the port counts from.
        alarm = self.alarm.time.TimeAlarm(epoch_time=1_000_010)
        self.assertEqual(alarm.monotonic_time, 110.0)

    def test_a_monotonic_time_is_kept(self):
        self.assertEqual(self.alarm.time.TimeAlarm(monotonic_time=105.5).monotonic_time, 105.5)

    def test_epoch_time_must_be_an_integer(self):
        with self.assertRaises(TypeError):
            self.alarm.time.TimeAlarm(epoch_time=1_000_010.5)

    def test_a_pin_alarm_needs_its_level_by_keyword(self):
        with self.assertRaises(TypeError):
            self.alarm.pin.PinAlarm(21)
        with self.assertRaises(TypeError):
            self.alarm.pin.PinAlarm(21, False)

    def test_a_pin_alarm_wakes_on_a_level_not_an_edge(self):
        with self.assertRaisesRegex(ValueError, "edge"):
            self.alarm.pin.PinAlarm(21, value=False, edge=True)

    def test_a_pin_is_a_number_or_a_machine_pin(self):
        a = self.alarm
        self.assertEqual(a.pin.PinAlarm(21, value=False)._number, 21)
        self.assertEqual(a.pin.PinAlarm(FakePin(17), value=True)._number, 17)
        self.assertEqual(a.pin.PinAlarm(21, value=False).pin.number, 21)
        with self.assertRaises(TypeError):
            a.pin.PinAlarm("D5", value=False)
        with self.assertRaises(TypeError):
            a.pin.PinAlarm(object(), value=False)

    def test_value_reads_back(self):
        a = self.alarm
        self.assertIs(a.pin.PinAlarm(21, value=False).value, False)
        self.assertIs(a.pin.PinAlarm(21, value=True).value, True)

    def test_a_pull_on_an_input_only_pin_is_refused(self):
        implementation = _impl(name="micropython", _machine="ESP32 module with ESP32")
        with mock.patch.object(sys, "implementation", implementation):
            with self.assertRaisesRegex(ValueError, "input-only"):
                self.alarm.pin.PinAlarm(34, value=False, pull=True)
            self.alarm.pin.PinAlarm(34, value=False)  # no pull: an input is fine
            self.alarm.pin.PinAlarm(21, value=False, pull=True)

    def test_a_pull_is_not_refused_on_an_s3_pin_numbered_like_one(self):
        implementation = _impl(name="micropython", _machine="Generic ESP32S3 module with ESP32-S3")
        with mock.patch.object(sys, "implementation", implementation):
            self.alarm.pin.PinAlarm(35, value=False, pull=True)

    def test_a_touch_alarm_says_why_it_cannot_exist(self):
        with self.assertRaisesRegex(NotImplementedError, "threshold"):
            self.alarm.touch.TouchAlarm(1)


class LightSleepTests(unittest.TestCase):
    def test_no_alarms_returns_at_once_without_sleeping(self):
        chip = Chip()
        a = load(chip)
        self.assertIsNone(a.light_sleep_until_alarms())
        self.assertEqual(chip.log, [])

    def test_a_time_alarm_sleeps_for_its_remaining_milliseconds_and_comes_back(self):
        chip = Chip(wake_reason=TIMER)
        a = load(chip)
        wake = a.time.TimeAlarm(monotonic_time=102.5)
        self.assertIs(a.light_sleep_until_alarms(wake), wake)
        self.assertEqual(chip.calls("lightsleep"), [("lightsleep", 2500)])
        self.assertIs(a.wake_alarm, wake)

    def test_a_time_alarm_already_due_sleeps_zero(self):
        chip = Chip(wake_reason=TIMER)
        a = load(chip)
        wake = a.time.TimeAlarm(monotonic_time=100.0)
        a.light_sleep_until_alarms(wake)
        self.assertEqual(chip.calls("lightsleep"), [("lightsleep", 0)])

    def test_it_clears_what_an_earlier_sleep_set_before_setting_its_own(self):
        chip = Chip(wake_reason=TIMER)
        a = load(chip)
        a.light_sleep_until_alarms(a.time.TimeAlarm(monotonic_time=101.0))
        names = [entry[0] for entry in chip.log]
        self.assertEqual(names[:4], ["wake_on_touch", "wake_on_gpio", "wake_on_ext0", "wake_on_ext1"])
        self.assertEqual(chip.log[0][1], (False,))
        self.assertEqual(chip.log[1][2], {"pins": (), "level": False})
        self.assertEqual(chip.log[2][2], {"pin": None, "level": "all-low"})
        self.assertEqual(chip.log[3][2], {"pins": (), "level": "all-low"})

    def test_a_low_pin_wakes_light_sleep_and_is_the_alarm_returned(self):
        chip = Chip(wake_reason=7, wake_pins=(21,))
        a = load(chip)
        crown = a.pin.PinAlarm(21, value=False)
        clock = a.pin.PinAlarm(17, value=False)
        self.assertIs(a.light_sleep_until_alarms(clock, crown), crown)
        gpio = chip.calls("wake_on_gpio")
        self.assertEqual(gpio[1][2], {"pins": (17, 21), "level": False})
        self.assertEqual(chip.calls("lightsleep"), [("lightsleep",)])  # no time alarm: no timeout
        self.assertIs(a.wake_alarm, crown)

    def test_when_the_chip_names_no_pin_the_asserted_line_decides(self):
        chip = Chip(wake_reason=7, wake_pins=())
        a = load(chip)
        FakePin.levels = {21: 1, 17: 0}
        crown = a.pin.PinAlarm(21, value=False)
        clock = a.pin.PinAlarm(17, value=False)
        self.assertIs(a.light_sleep_until_alarms(crown, clock), clock)

    def test_one_armed_pin_is_the_answer_when_its_pulse_has_already_ended(self):
        chip = Chip(wake_reason=7)
        a = load(chip)
        FakePin.levels = {21: 1}
        crown = a.pin.PinAlarm(21, value=False)
        self.assertIs(a.light_sleep_until_alarms(crown), crown)

    def test_with_several_pins_and_none_asserted_it_does_not_guess(self):
        chip = Chip(wake_reason=7)
        a = load(chip)
        FakePin.levels = {21: 1, 17: 1}
        self.assertIsNone(a.light_sleep_until_alarms(a.pin.PinAlarm(21, value=False), a.pin.PinAlarm(17, value=False)))

    def test_a_timer_wake_with_a_pin_armed_returns_the_time_alarm(self):
        chip = Chip(wake_reason=TIMER)
        a = load(chip)
        wake = a.time.TimeAlarm(monotonic_time=101.0)
        self.assertIs(a.light_sleep_until_alarms(a.pin.PinAlarm(21, value=False), wake), wake)

    def test_a_high_pin_wakes_on_high(self):
        chip = Chip(wake_reason=7, wake_pins=(14,))
        a = load(chip)
        a.light_sleep_until_alarms(a.pin.PinAlarm(14, value=True))
        self.assertEqual(chip.calls("wake_on_gpio")[1][2], {"pins": (14,), "level": True})

    def test_the_pin_wake_is_cleared_after_the_sleep(self):
        chip = Chip(wake_reason=7, wake_pins=(21,))
        a = load(chip)
        a.light_sleep_until_alarms(a.pin.PinAlarm(21, value=False))
        self.assertEqual(chip.calls("wake_on_gpio")[-1][2], {"pins": (), "level": False})
        self.assertEqual(chip.log[-1][0], "wake_on_gpio")

    def test_the_pin_wake_is_cleared_when_the_sleep_fails(self):
        chip = Chip(wake_reason=7)
        a = load(chip)

        def fail(*args):
            raise OSError("no sleep")

        chip.machine.lightsleep = fail
        with self.assertRaises(OSError):
            a.light_sleep_until_alarms(a.pin.PinAlarm(21, value=False))
        self.assertEqual(chip.calls("wake_on_gpio")[-1][2], {"pins": (), "level": False})

    def test_pads_are_released_and_a_pull_follows_the_level(self):
        chip = Chip(wake_reason=7, wake_pins=(21,))
        a = load(chip)
        a.light_sleep_until_alarms(a.pin.PinAlarm(21, value=False, pull=True), a.pin.PinAlarm(17, value=False))
        self.assertEqual(chip.pins_made, [(21, 1, 2, False), (17, 1, None, False)])
        chip.pins_made.clear()
        chip.wake_pins_value = (14,)
        a.light_sleep_until_alarms(a.pin.PinAlarm(14, value=True, pull=True))
        self.assertEqual(chip.pins_made[0], (14, 1, 3, False))

    def test_mixed_levels_are_refused_before_anything_is_set(self):
        chip = Chip()
        a = load(chip)
        with self.assertRaisesRegex(ValueError, "same value"):
            a.light_sleep_until_alarms(a.pin.PinAlarm(21, value=False), a.pin.PinAlarm(14, value=True))
        self.assertEqual(chip.log, [])

    def test_two_time_alarms_are_refused(self):
        a = load(Chip())
        with self.assertRaisesRegex(ValueError, "Only one"):
            a.light_sleep_until_alarms(a.time.TimeAlarm(monotonic_time=101.0), a.time.TimeAlarm(monotonic_time=102.0))

    def test_something_that_is_not_an_alarm_is_refused(self):
        a = load(Chip())
        with self.assertRaisesRegex(TypeError, "Alarm"):
            a.light_sleep_until_alarms(21)


class DeepSleepTests(unittest.TestCase):
    def test_a_time_alarm_deep_sleeps_for_its_milliseconds(self):
        chip = Chip()
        a = load(chip)
        with self.assertRaises(Slept):
            a.exit_and_deep_sleep_until_alarms(a.time.TimeAlarm(monotonic_time=130.0))
        self.assertEqual(chip.calls("deepsleep"), [("deepsleep", 30000)])
        self.assertEqual(chip.calls("wake_on_ext1")[-1][2], {"pins": (), "level": "all-low"})  # only the clear

    def test_a_high_pin_wakes_through_ext1_on_any_high(self):
        chip = Chip()
        a = load(chip)
        with self.assertRaises(Slept):
            a.exit_and_deep_sleep_until_alarms(a.pin.PinAlarm(14, value=True), a.pin.PinAlarm(16, value=True), a.time.TimeAlarm(monotonic_time=110.0))
        self.assertEqual(chip.calls("wake_on_ext1")[-1][2], {"pins": (14, 16), "level": "any-high"})
        self.assertEqual(chip.calls("deepsleep"), [("deepsleep", 10000)])

    def test_a_low_pin_wakes_through_ext1_on_low(self):
        chip = Chip()
        a = load(chip)
        with self.assertRaises(Slept):
            a.exit_and_deep_sleep_until_alarms(a.pin.PinAlarm(21, value=False))
        self.assertEqual(chip.calls("wake_on_ext1")[-1][2], {"pins": (21,), "level": "all-low"})
        self.assertEqual(chip.calls("deepsleep"), [("deepsleep",)])

    def test_a_pin_wake_left_in_the_chip_is_not_used(self):
        chip = Chip()
        a = load(chip)
        with self.assertRaises(Slept):
            a.exit_and_deep_sleep_until_alarms(a.time.TimeAlarm(monotonic_time=110.0))
        # Every source is cleared before the sleep, in the order the chip keeps them.
        self.assertEqual([entry[0] for entry in chip.log[:4]], ["wake_on_touch", "wake_on_gpio", "wake_on_ext0", "wake_on_ext1"])

    def test_more_than_one_low_pin_is_refused_not_wired_to_wake_on_all(self):
        chip = Chip()
        a = load(chip)
        with self.assertRaisesRegex(ValueError, "one low pin"):
            a.exit_and_deep_sleep_until_alarms(a.pin.PinAlarm(21, value=False), a.pin.PinAlarm(17, value=False))
        self.assertEqual(chip.calls("deepsleep"), [])

    def test_a_pull_is_refused_in_deep_sleep(self):
        chip = Chip()
        a = load(chip)
        with self.assertRaisesRegex(NotImplementedError, "pull"):
            a.exit_and_deep_sleep_until_alarms(a.pin.PinAlarm(21, value=False, pull=True))
        self.assertEqual(chip.calls("deepsleep"), [])

    def test_preserve_dios_is_refused(self):
        a = load(Chip())
        with self.assertRaisesRegex(NotImplementedError, "preserve_dios"):
            a.exit_and_deep_sleep_until_alarms(a.time.TimeAlarm(monotonic_time=110.0), preserve_dios=(object(),))

    def test_a_pin_that_is_not_an_rtc_pin_says_so(self):
        chip = Chip()
        a = load(chip)

        def refuse(*args, **kwargs):
            if kwargs.get("pins"):
                raise ValueError("invalid pin")

        chip.esp32.wake_on_ext1 = refuse
        with self.assertRaisesRegex(ValueError, "RTC pin"):
            a.exit_and_deep_sleep_until_alarms(a.pin.PinAlarm(30, value=True))
        self.assertEqual(chip.calls("deepsleep"), [])

    def test_a_chip_without_ext1_wakes_on_gpio(self):
        chip = Chip()
        del chip.esp32.wake_on_ext1
        a = load(chip)
        with self.assertRaises(Slept):
            a.exit_and_deep_sleep_until_alarms(a.pin.PinAlarm(4, value=True))
        self.assertEqual(chip.calls("wake_on_gpio")[-1][2], {"pins": (4,), "level": True})


class WakeAlarmTests(unittest.TestCase):
    def test_after_a_power_on_there_is_no_wake_alarm(self):
        self.assertIsNone(load(Chip(reset_cause=1)).wake_alarm)

    def test_after_a_soft_reset_there_is_no_wake_alarm(self):
        self.assertIsNone(load(Chip(reset_cause=SOFT, wake_reason=TIMER)).wake_alarm)

    def test_a_timer_wake_is_a_time_alarm(self):
        a = load(Chip(reset_cause=DEEPSLEEP, wake_reason=TIMER))
        self.assertIsInstance(a.wake_alarm, a.time.TimeAlarm)
        self.assertEqual(a.wake_alarm.monotonic_time, 0.0)

    def test_an_ext1_wake_is_a_pin_alarm_that_names_its_pin(self):
        a = load(Chip(reset_cause=DEEPSLEEP, wake_reason=EXT1, wake_pins=(17,)))
        self.assertIsInstance(a.wake_alarm, a.pin.PinAlarm)
        self.assertEqual(a.wake_alarm.pin.number, 17)

    def test_an_ext0_wake_is_a_pin_alarm_with_no_pin_rather_than_a_guess(self):
        a = load(Chip(reset_cause=DEEPSLEEP, wake_reason=EXT0, wake_pins=()))
        self.assertIsInstance(a.wake_alarm, a.pin.PinAlarm)
        self.assertIsNone(a.wake_alarm.pin)

    def test_an_unknown_cause_is_none(self):
        self.assertIsNone(load(Chip(reset_cause=DEEPSLEEP, wake_reason=9)).wake_alarm)


class OtherPortTests(unittest.TestCase):
    """A port with no ``esp32`` module: time alarms only."""

    def test_light_sleep_on_a_time_alarm(self):
        chip = Chip(esp32=False)
        a = load(chip)
        wake = a.time.TimeAlarm(monotonic_time=103.0)
        self.assertIs(a.light_sleep_until_alarms(wake), wake)
        self.assertEqual(chip.calls("lightsleep"), [("lightsleep", 3000)])

    def test_deep_sleep_on_a_time_alarm(self):
        chip = Chip(esp32=False)
        a = load(chip)
        with self.assertRaises(Slept):
            a.exit_and_deep_sleep_until_alarms(a.time.TimeAlarm(monotonic_time=103.0))
        self.assertEqual(chip.calls("deepsleep"), [("deepsleep", 3000)])

    def test_a_pin_alarm_is_refused_not_dropped(self):
        chip = Chip(esp32=False)
        a = load(chip)
        pin_alarm = a.pin.PinAlarm(5, value=False)
        with self.assertRaisesRegex(NotImplementedError, "PinAlarm"):
            a.light_sleep_until_alarms(pin_alarm, a.time.TimeAlarm(monotonic_time=103.0))
        with self.assertRaisesRegex(NotImplementedError, "PinAlarm"):
            a.exit_and_deep_sleep_until_alarms(pin_alarm)
        self.assertEqual(chip.log, [])

    def test_there_is_no_wake_alarm_and_no_sleep_memory(self):
        a = load(Chip(esp32=False))
        self.assertIsNone(a.wake_alarm)
        with self.assertRaises(NotImplementedError):
            a.sleep_memory[0]
        self.assertEqual(len(a.sleep_memory), 0)
        self.assertFalse(a.sleep_memory)


class SleepMemoryTests(unittest.TestCase):
    def test_it_is_two_kilobytes_of_zeros_on_a_fresh_chip(self):
        a = load(Chip())
        self.assertEqual(len(a.sleep_memory), 2048)
        self.assertTrue(a.sleep_memory)
        self.assertEqual(a.sleep_memory[0], 0)
        self.assertEqual(a.sleep_memory[2047], 0)

    def test_a_byte_written_is_stored_in_the_rtc(self):
        chip = Chip()
        a = load(chip)
        a.sleep_memory[3] = 0xA5
        self.assertEqual(chip.rtc[3], 0xA5)
        self.assertEqual(len(chip.rtc), 2048)

    def test_what_was_written_before_the_deep_sleep_is_there_after_it(self):
        chip = Chip()
        a = load(chip)
        a.sleep_memory[0:4] = b"wake"
        a.sleep_memory[10] = 42
        after = load(Chip(reset_cause=DEEPSLEEP, wake_reason=TIMER, rtc=chip.rtc))
        self.assertEqual(after.sleep_memory[0:4], bytearray(b"wake"))
        self.assertEqual(after.sleep_memory[10], 42)

    def test_a_slice_reads_back_and_a_negative_index_counts_from_the_end(self):
        a = load(Chip(rtc=b"abcdef"))
        self.assertEqual(a.sleep_memory[1:3], bytearray(b"bc"))
        self.assertEqual(a.sleep_memory[:2], bytearray(b"ab"))
        self.assertEqual(a.sleep_memory[2046:], bytearray(2))
        self.assertEqual(a.sleep_memory[-1], 0)
        a.sleep_memory[-1] = 7
        self.assertEqual(a.sleep_memory[2047], 7)

    def test_the_checks_match_circuitpythons(self):
        a = load(Chip())
        with self.assertRaises(IndexError):
            a.sleep_memory[2048]
        with self.assertRaises(IndexError):
            a.sleep_memory[2048] = 1
        with self.assertRaises(ValueError):
            a.sleep_memory[0] = 256
        with self.assertRaises(ValueError):
            a.sleep_memory[0] = -1
        with self.assertRaisesRegex(ValueError, "different lengths"):
            a.sleep_memory[0:2] = b"abc"
        with self.assertRaises(NotImplementedError):
            a.sleep_memory[0:4:2]
        with self.assertRaises(NotImplementedError):
            a.sleep_memory[0:2] = [1, 2]


class CircuitPythonTests(unittest.TestCase):
    def test_importing_it_on_circuitpython_says_the_native_module_is_missing(self):
        implementation = _impl(name="circuitpython")
        with mock.patch.object(sys, "implementation", implementation):
            with self.assertRaisesRegex(ImportError, "native alarm"):
                load(Chip())


class BoarddevPinTests(unittest.TestCase):
    """``boarddev.pin()`` returns each interpreter's own pin object."""

    def setUp(self):
        import boarddev

        self.boarddev = boarddev

    def test_micropython_gets_a_machine_pin_from_a_number_or_a_name(self):
        made = []

        class Pin:
            def __init__(self, ident):
                made.append(ident)

        machine = types.ModuleType("machine")
        machine.Pin = Pin
        with mock.patch.dict(sys.modules, {"machine": machine}):
            first = self.boarddev.pin(21)
            self.boarddev.pin("X1")
            self.assertIs(self.boarddev.pin(first), first)
            with self.assertRaises(TypeError):
                self.boarddev.pin(2.5)
        self.assertEqual(made, [21, "X1"])

    def _circuitpython(self):
        class Pin:
            def __init__(self, name):
                self.name = name

        board = types.ModuleType("board")
        board.CROWN = Pin("crown")
        microcontroller = types.ModuleType("microcontroller")
        microcontroller.Pin = Pin
        microcontroller.pin = types.SimpleNamespace(GPIO21=Pin("gpio21"), GP4=Pin("gp4"))
        implementation = _impl(name="circuitpython")
        patches = mock.patch.dict(sys.modules, {"board": board, "microcontroller": microcontroller})
        return Pin, board, microcontroller, patches, mock.patch.object(sys, "implementation", implementation)

    def test_circuitpython_gets_the_microcontroller_pin_from_a_number_a_name_or_a_pin(self):
        Pin, board, microcontroller, modules, implementation = self._circuitpython()
        with modules, implementation:
            self.assertIs(self.boarddev.pin(21), microcontroller.pin.GPIO21)
            self.assertIs(self.boarddev.pin(4), microcontroller.pin.GP4)
            self.assertIs(self.boarddev.pin("CROWN"), board.CROWN)
            self.assertIs(self.boarddev.pin("GPIO21"), microcontroller.pin.GPIO21)
            self.assertIs(self.boarddev.pin(board.CROWN), board.CROWN)

    def test_circuitpython_takes_the_pin_inside_a_shim_machine_pin(self):
        Pin, board, microcontroller, modules, implementation = self._circuitpython()
        shim = types.SimpleNamespace(id=microcontroller.pin.GPIO21)
        with modules, implementation:
            self.assertIs(self.boarddev.pin(shim), microcontroller.pin.GPIO21)

    def test_circuitpython_names_what_is_missing(self):
        Pin, board, microcontroller, modules, implementation = self._circuitpython()
        with modules, implementation:
            with self.assertRaisesRegex(ValueError, "GPIO99"):
                self.boarddev.pin(99)
            with self.assertRaisesRegex(ValueError, "NOPE"):
                self.boarddev.pin("NOPE")
            with self.assertRaises(TypeError):
                self.boarddev.pin(2.5)


if __name__ == "__main__":
    unittest.main()
