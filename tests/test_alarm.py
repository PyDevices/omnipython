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


class Registers:
    """``machine.mem32``: reads 0x10000000 (a pull-down on) until written."""

    def __init__(self, regs):
        self.regs = regs

    def __getitem__(self, address):
        return self.regs.get(address, 0x10000000)

    def __setitem__(self, address, value):
        self.regs[address] = value


class FakeUSB:
    """``machine.USBDevice``: the console runs, the object says it is off."""

    BUILTIN_DEFAULT = "default"
    BUILTIN_NONE = "none"
    instances = []

    def __init__(self):
        self.is_active = False
        self.builtin_driver = FakeUSB.BUILTIN_NONE
        self.calls = []

    def active(self, value=None):
        if value is None:
            return self.is_active
        self.calls.append(("active", value))
        self.is_active = value


def chip_named(name):
    """Patch ``sys.implementation`` to describe *name*, e.g. ``"ESP32-S3"``."""
    return mock.patch.object(sys, "implementation", _impl(name="micropython", _machine="Some board with %s" % name))


class Chip:
    """The fake ``machine`` and ``esp32`` for one test."""

    def __init__(self, esp32=True, reset_cause=SOFT, wake_reason=0, wake_pins=(), rtc=b"", usb=False):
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
        # RTC pad registers start as the S3 leaves them: pull-down on.
        self.regs = {}
        machine.mem32 = Registers(self.regs)
        self.usb = None
        if usb:
            self.usb = FakeUSB()
            usb_class = type("USBDevice", (FakeUSB,), {})
            device = self.usb
            usb_class.__new__ = lambda cls: device
            usb_class.__init__ = lambda self: None
            machine.USBDevice = usb_class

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

            # What is switched on, and the refusals ports/esp32/modesp32.c makes: touch and ULP
            # won't change while a gpio or ext0 wake is set, and gpio and ext0 won't change
            # (even to clear) while touch is on. gpio also refuses beside ULP.
            self.armed = {"touch": False, "ulp": False, "gpio": False, "ext0": False, "ext1": False}
            armed = self.armed

            def refuse(*names):
                if any(armed[name] for name in names):
                    raise ValueError("no resources")

            def recorder(name):
                def record(*args, **kwargs):
                    log.append((name, args, {k: self._pin_numbers(v) for k, v in kwargs.items()}))
                    if name == "wake_on_touch":
                        refuse("ext0", "gpio")
                        armed["touch"] = bool(args[0])
                    elif name == "wake_on_ulp":
                        refuse("ext0", "gpio")
                        armed["ulp"] = bool(args[0])
                    elif name == "wake_on_gpio":
                        refuse("ulp", "touch")
                        armed["gpio"] = bool(kwargs.get("pins"))
                    elif name == "wake_on_ext0":
                        refuse("touch")
                        armed["ext0"] = kwargs.get("pin") is not None
                    else:
                        armed["ext1"] = bool(kwargs.get("pins"))

                return record

            for name in ("wake_on_touch", "wake_on_ulp", "wake_on_gpio", "wake_on_ext0", "wake_on_ext1"):
                setattr(module, name, recorder(name))
            self.esp32 = module
        else:
            self.esp32 = None

    @staticmethod
    def _pin_numbers(value):
        if isinstance(value, tuple):
            return tuple(item.number for item in value)
        if isinstance(value, FakePin):
            return value.number
        return value

    def calls(self, name):
        return [entry for entry in self.log if entry[0] == name]


def load(chip, now=100.0, epoch=1_000_000, step=0.0):
    """Import a fresh ``alarm`` on *chip*, with the clock at *now* and ``time.time()`` at *epoch*.

    With a *step*, the monotonic clock moves on that much at every read.
    """
    clock = types.ModuleType("time")
    reads = [now]

    def monotonic():
        value = reads[0]
        reads[0] += step
        return value

    clock.monotonic = monotonic
    clock.time = lambda: epoch
    clock.sleep_ms = lambda ms: chip.log.append(("sleep_ms", ms))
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

    def test_a_time_alarm_already_due_is_returned_without_sleeping(self):
        # machine.lightsleep(0) sleeps for good on the ESP32-S3.
        for now in (100.0, 100.5):
            chip = Chip(wake_reason=TIMER)
            a = load(chip)
            wake = a.time.TimeAlarm(monotonic_time=100.0)
            a._time.monotonic = lambda now=now: now  # the alarm was made earlier and is reused
            self.assertIs(a.light_sleep_until_alarms(wake), wake)
            self.assertIs(a.wake_alarm, wake)
            self.assertEqual(chip.calls("lightsleep"), [])

    def test_a_sleep_refused_with_the_time_alarm_almost_due_returns_it(self):
        for code in (-258, -259):
            for ms in (1, 2, 5, 20):
                chip = Chip(wake_reason=7)
                a = load(chip)
                wake = a.time.TimeAlarm(monotonic_time=100.0 + ms / 1000)

                def refuse(*args, code=code):
                    raise OSError(code, "refused")

                chip.machine.lightsleep = refuse
                self.assertIs(a.light_sleep_until_alarms(wake), wake, (code, ms))
                self.assertIs(a.wake_alarm, wake)
                self.assertEqual(chip.calls("sleep_ms"), [("sleep_ms", ms)])

    def test_a_sleep_refused_with_a_long_time_left_still_raises(self):
        chip = Chip(wake_reason=7)
        a = load(chip)

        def refuse(*args):
            raise OSError(-259, "refused")

        chip.machine.lightsleep = refuse
        with self.assertRaises(OSError):
            a.light_sleep_until_alarms(a.time.TimeAlarm(monotonic_time=130.0))

    def test_it_clears_what_an_earlier_sleep_set_before_setting_its_own(self):
        chip = Chip(wake_reason=TIMER)
        a = load(chip)
        a.light_sleep_until_alarms(a.time.TimeAlarm(monotonic_time=101.0))
        names = [entry[0] for entry in chip.log]
        self.assertEqual(names[:3], ["wake_on_ext1", "wake_on_gpio", "wake_on_ext0"])
        self.assertEqual(chip.log[0][2], {"pins": (), "level": "all-low"})
        self.assertEqual(chip.log[1][2], {"pins": (), "level": False})
        self.assertEqual(chip.log[2][2], {"pin": None, "level": "all-low"})
        self.assertNotIn("wake_on_touch", names)  # touch and ULP are the program's own
        self.assertNotIn("wake_on_ulp", names)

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

    def test_a_pin_already_at_its_level_ends_the_sleep_at_once(self):
        chip = Chip(wake_reason=7)
        a = load(chip)
        FakePin.levels = {17: 0, 21: 1}
        self.addCleanup(FakePin.levels.clear)

        def reject(*args):
            raise OSError(-259, "ESP_ERR_INVALID_STATE")

        chip.machine.lightsleep = reject
        clock = a.pin.PinAlarm(17, value=False)
        crown = a.pin.PinAlarm(21, value=False)
        self.assertIs(a.light_sleep_until_alarms(crown, clock), clock)
        self.assertIs(a.wake_alarm, clock)
        self.assertEqual(chip.calls("wake_on_gpio")[-1][2], {"pins": (), "level": False})

    def test_a_refused_sleep_with_every_pin_clear_still_raises(self):
        chip = Chip(wake_reason=7)
        a = load(chip)
        FakePin.levels = {17: 1}
        self.addCleanup(FakePin.levels.clear)

        def reject(*args):
            raise OSError(-259, "ESP_ERR_INVALID_STATE")

        chip.machine.lightsleep = reject
        with self.assertRaises(OSError):
            a.light_sleep_until_alarms(a.pin.PinAlarm(17, value=False))

    def test_another_error_raises_even_when_a_pin_is_at_its_level(self):
        chip = Chip(wake_reason=7)
        a = load(chip)
        FakePin.levels = {17: 0}
        self.addCleanup(FakePin.levels.clear)

        def fail(*args):
            raise OSError(-1, "other")

        chip.machine.lightsleep = fail
        with self.assertRaises(OSError):
            a.light_sleep_until_alarms(a.pin.PinAlarm(17, value=False))

    def test_usb_comes_back_after_a_refused_sleep(self):
        chip = Chip(wake_reason=7, usb=True)
        a = load(chip)

        def reject(*args):
            raise OSError(-259, "ESP_ERR_INVALID_STATE")

        chip.machine.lightsleep = reject
        with self.assertRaises(OSError):
            a.light_sleep_until_alarms(a.time.TimeAlarm(monotonic_time=101.0))
        self.assertEqual(chip.usb.calls, [("active", True)])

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


class UsbAfterLightSleepTests(unittest.TestCase):
    """The native USB console stops in a light sleep; Python starts it again."""

    def test_a_console_nothing_configured_is_started_again(self):
        chip = Chip(wake_reason=TIMER, usb=True)
        a = load(chip)
        a.light_sleep_until_alarms(a.time.TimeAlarm(monotonic_time=101.0))
        self.assertEqual(chip.usb.calls, [("active", True)])
        self.assertEqual(chip.usb.builtin_driver, FakeUSB.BUILTIN_DEFAULT)

    def test_it_is_started_after_the_sleep_not_before(self):
        chip = Chip(wake_reason=TIMER, usb=True)
        a = load(chip)
        order = []
        chip.machine.lightsleep = lambda *args: order.append(("sleep", list(chip.usb.calls)))
        a.light_sleep_until_alarms(a.time.TimeAlarm(monotonic_time=101.0))
        self.assertEqual(order, [("sleep", [])])
        self.assertEqual(chip.usb.calls, [("active", True)])

    def test_a_pin_wake_starts_it_too(self):
        chip = Chip(wake_reason=7, wake_pins=(21,), usb=True)
        a = load(chip)
        a.light_sleep_until_alarms(a.pin.PinAlarm(21, value=False))
        self.assertEqual(chip.usb.calls, [("active", True)])

    def test_a_port_that_is_not_an_esp32_leaves_usb_alone(self):
        chip = Chip(esp32=False, usb=True)
        a = load(chip)
        a.light_sleep_until_alarms(a.time.TimeAlarm(monotonic_time=101.0))
        self.assertEqual(chip.usb.calls, [])
        self.assertEqual(chip.usb.builtin_driver, FakeUSB.BUILTIN_NONE)

    def test_usb_a_program_already_set_up_is_left_alone(self):
        chip = Chip(wake_reason=TIMER, usb=True)
        chip.usb.is_active = True
        chip.usb.builtin_driver = "mine"
        a = load(chip)
        a.light_sleep_until_alarms(a.time.TimeAlarm(monotonic_time=101.0))
        self.assertEqual(chip.usb.calls, [])
        self.assertEqual(chip.usb.builtin_driver, "mine")

    def test_usb_a_program_set_up_stays_its_own_when_the_sleep_stops_it(self):
        chip = Chip(wake_reason=TIMER, usb=True)
        chip.usb.is_active = True
        chip.usb.builtin_driver = "mine"
        a = load(chip)

        def stop(*args):
            chip.usb.is_active = False

        chip.machine.lightsleep = stop
        a.light_sleep_until_alarms(a.time.TimeAlarm(monotonic_time=101.0))
        self.assertEqual(chip.usb.calls, [])
        self.assertEqual(chip.usb.builtin_driver, "mine")

    def test_restore_usb_false_leaves_it_alone(self):
        chip = Chip(wake_reason=TIMER, usb=True)
        a = load(chip)
        a.restore_usb = False
        a.light_sleep_until_alarms(a.time.TimeAlarm(monotonic_time=101.0))
        self.assertEqual(chip.usb.calls, [])

    def test_a_board_without_usbdevice_sleeps_as_before(self):
        chip = Chip(wake_reason=TIMER)
        a = load(chip)
        wake = a.time.TimeAlarm(monotonic_time=101.0)
        self.assertIs(a.light_sleep_until_alarms(wake), wake)

    def test_deep_sleep_does_not_touch_usb(self):
        chip = Chip(usb=True)
        a = load(chip)
        with self.assertRaises(Slept):
            a.exit_and_deep_sleep_until_alarms(a.time.TimeAlarm(monotonic_time=110.0))
        self.assertEqual(chip.usb.calls, [])


class DeepSleepTests(unittest.TestCase):
    def test_a_time_alarm_deep_sleeps_for_its_milliseconds(self):
        chip = Chip()
        a = load(chip)
        with self.assertRaises(Slept):
            a.exit_and_deep_sleep_until_alarms(a.time.TimeAlarm(monotonic_time=130.0))
        self.assertEqual(chip.calls("deepsleep"), [("deepsleep", 30000)])
        self.assertEqual(chip.calls("wake_on_ext1")[-1][2], {"pins": (), "level": "all-low"})  # only the clear

    def test_a_time_alarm_already_due_deep_sleeps_one_millisecond_not_forever(self):
        # machine.deepsleep(0) would sleep for good.
        chip = Chip()
        a = load(chip)
        wake = a.time.TimeAlarm(monotonic_time=100.0)
        a._time.monotonic = lambda: 101.0
        with self.assertRaises(Slept):
            a.exit_and_deep_sleep_until_alarms(wake)
        self.assertEqual(chip.calls("deepsleep"), [("deepsleep", 1)])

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
        # Every pin wake is cleared before the sleep; touch and ULP are left to the program.
        self.assertEqual([entry[0] for entry in chip.log[:3]], ["wake_on_ext1", "wake_on_gpio", "wake_on_ext0"])

    def test_a_pull_on_a_chip_whose_pads_are_unknown_is_refused(self):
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


S3_21 = 0x600084D8  # GPIO21's RTC pad register on the ESP32-S3
S3_17 = 0x600084C8
S2_21 = 0x3F4084D8
PULL_UP, PULL_DOWN = 1 << 27, 1 << 28


class DeepSleepPullTests(unittest.TestCase):
    """A pull set in the RTC pad register is the one that survives deep sleep."""

    def sleep(self, chip, name, make):
        a = load(chip)
        with chip_named(name):
            with self.assertRaises(Slept):
                a.exit_and_deep_sleep_until_alarms(*make(a))
        return a

    def test_s3_pull_up_sets_the_pad_pull_up_and_clears_the_pull_down(self):
        chip = Chip()
        self.sleep(chip, "ESP32-S3", lambda a: (a.pin.PinAlarm(21, value=False, pull=True),))
        self.assertEqual(chip.regs[S3_21], PULL_UP)

    def test_s3_pull_down_for_a_high_pin(self):
        chip = Chip()
        self.sleep(chip, "ESP32-S3", lambda a: (a.pin.PinAlarm(17, value=True, pull=True),))
        self.assertEqual(chip.regs[S3_17], PULL_DOWN)

    def test_s3_without_a_pull_clears_what_the_chip_left_on(self):
        chip = Chip()
        self.sleep(chip, "ESP32-S3", lambda a: (a.pin.PinAlarm(21, value=False),))
        self.assertEqual(chip.regs[S3_21], 0)

    def test_the_other_bits_of_the_register_are_kept(self):
        chip = Chip()
        chip.regs[S3_21] = 0x10000000 | 0x0000ABCD
        self.sleep(chip, "ESP32-S3", lambda a: (a.pin.PinAlarm(21, value=False, pull=True),))
        self.assertEqual(chip.regs[S3_21], PULL_UP | 0x0000ABCD)

    def test_s2_uses_its_own_base_address(self):
        chip = Chip()
        self.sleep(chip, "ESP32-S2", lambda a: (a.pin.PinAlarm(21, value=False, pull=True),))
        self.assertEqual(chip.regs[S2_21], PULL_UP)
        self.assertNotIn(S3_21, chip.regs)

    def test_a_pad_the_chip_has_no_rtc_register_for_is_refused(self):
        chip = Chip()
        a = load(chip)
        with chip_named("ESP32-S3"):
            with self.assertRaisesRegex(ValueError, "not an RTC pin"):
                a.exit_and_deep_sleep_until_alarms(a.pin.PinAlarm(30, value=False, pull=True))
        self.assertEqual(chip.calls("deepsleep"), [])

    def test_the_original_esp32_pulls_through_the_pin(self):
        chip = Chip()
        self.sleep(chip, "ESP32", lambda a: (a.pin.PinAlarm(4, value=False, pull=True), a.pin.PinAlarm(13, value=False)) [:1])
        self.assertIn((4, 1, 2, False), chip.pins_made)
        self.assertEqual(chip.regs, {})

    def test_the_original_esp32_clears_a_pull_it_was_not_asked_for(self):
        chip = Chip()
        self.sleep(chip, "ESP32", lambda a: (a.pin.PinAlarm(4, value=False),))
        self.assertIn((4, 1, None, False), chip.pins_made)

    def test_pins_left_without_a_pull_get_no_pull_in_the_pin_call_either(self):
        chip = Chip()
        self.sleep(chip, "ESP32-S3", lambda a: (a.pin.PinAlarm(21, value=False),))
        self.assertIn((21, 1, None, False), chip.pins_made)

    def test_an_unknown_chip_keeps_refusing_a_pull(self):
        chip = Chip()
        a = load(chip)
        with chip_named("ESP32-C6"):
            with self.assertRaisesRegex(NotImplementedError, "RTC pad"):
                a.exit_and_deep_sleep_until_alarms(a.pin.PinAlarm(5, value=False, pull=True))


class DeepSleepSeveralPinsTests(unittest.TestCase):
    """How many pins, at which levels, and through ext0 or ext1."""

    def sleep(self, chip, name, make):
        a = load(chip)
        with chip_named(name):
            with self.assertRaises(Slept):
                a.exit_and_deep_sleep_until_alarms(*make(a))
        return a

    def test_s3_wakes_on_any_of_several_low_pins(self):
        chip = Chip()
        self.sleep(chip, "ESP32-S3", lambda a: (a.pin.PinAlarm(17, value=False), a.pin.PinAlarm(21, value=False)))
        self.assertEqual(chip.calls("wake_on_ext1")[-1][2], {"pins": (17, 21), "level": "all-low"})
        self.assertEqual(chip.calls("wake_on_ext0")[-1][2], {"pin": None, "level": "all-low"})  # the clear only

    def test_the_original_esp32_takes_one_low_pin_because_ext1_waits_for_all(self):
        chip = Chip()
        a = load(chip)
        with chip_named("ESP32"):
            with self.assertRaisesRegex(ValueError, "one low pin"):
                a.exit_and_deep_sleep_until_alarms(a.pin.PinAlarm(14, value=False), a.pin.PinAlarm(15, value=False))
        self.assertEqual(chip.calls("deepsleep"), [])

    def test_the_original_esp32_sends_its_one_low_pin_through_ext0_and_highs_through_ext1(self):
        chip = Chip()
        self.sleep(chip, "ESP32", lambda a: (a.pin.PinAlarm(14, value=False), a.pin.PinAlarm(15, value=True), a.pin.PinAlarm(25, value=True)))
        self.assertEqual(chip.calls("wake_on_ext0")[-1][2], {"pin": 14, "level": "all-low"})
        self.assertEqual(chip.calls("wake_on_ext1")[-1][2], {"pins": (15, 25), "level": "any-high"})

    def test_s3_gives_ext1_the_bigger_group_and_ext0_the_pin_left_over(self):
        chip = Chip()
        self.sleep(chip, "ESP32-S3", lambda a: (a.pin.PinAlarm(14, value=True), a.pin.PinAlarm(16, value=False), a.pin.PinAlarm(17, value=False)))
        self.assertEqual(chip.calls("wake_on_ext1")[-1][2], {"pins": (16, 17), "level": "all-low"})
        self.assertEqual(chip.calls("wake_on_ext0")[-1][2], {"pin": 14, "level": "any-high"})

    def test_s3_with_one_pin_at_each_level_puts_the_low_one_on_ext0(self):
        chip = Chip()
        self.sleep(chip, "ESP32-S3", lambda a: (a.pin.PinAlarm(21, value=False), a.pin.PinAlarm(14, value=True)))
        self.assertEqual(chip.calls("wake_on_ext0")[-1][2], {"pin": 21, "level": "all-low"})
        self.assertEqual(chip.calls("wake_on_ext1")[-1][2], {"pins": (14,), "level": "any-high"})

    def test_s3_refuses_two_pins_at_the_opposite_level(self):
        chip = Chip()
        a = load(chip)
        with chip_named("ESP32-S3"):
            with self.assertRaisesRegex(ValueError, "opposite"):
                a.exit_and_deep_sleep_until_alarms(
                    a.pin.PinAlarm(14, value=True), a.pin.PinAlarm(15, value=True), a.pin.PinAlarm(16, value=False), a.pin.PinAlarm(17, value=False)
                )
        self.assertEqual(chip.calls("deepsleep"), [])

    def test_a_chip_without_ext0_refuses_mixed_levels(self):
        chip = Chip()
        del chip.esp32.wake_on_ext0
        a = load(chip)
        with chip_named("ESP32-C6"):
            with self.assertRaisesRegex(ValueError, "same value"):
                a.exit_and_deep_sleep_until_alarms(a.pin.PinAlarm(4, value=False), a.pin.PinAlarm(5, value=True))

    def test_the_ext0_pin_is_noted_in_the_last_byte_of_the_rtc_memory(self):
        chip = Chip()
        self.sleep(chip, "ESP32-S3", lambda a: (a.pin.PinAlarm(21, value=False), a.pin.PinAlarm(14, value=True)))
        self.assertEqual(chip.rtc[2047], 0x80 | 22)

    def test_no_ext0_pin_leaves_the_note_empty(self):
        chip = Chip(rtc=bytes([0] * 2047 + [0x80 | 5]))
        self.sleep(chip, "ESP32-S3", lambda a: (a.pin.PinAlarm(21, value=False),))
        self.assertEqual(chip.rtc[2047], 0)

    def test_sleep_memory_is_kept_when_the_note_is_written(self):
        chip = Chip()
        a = load(chip)
        a.sleep_memory[0:3] = b"abc"
        with chip_named("ESP32-S3"):
            with self.assertRaises(Slept):
                a.exit_and_deep_sleep_until_alarms(a.pin.PinAlarm(21, value=False), a.pin.PinAlarm(14, value=True))
        self.assertEqual(chip.rtc[:3], b"abc")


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

    def test_an_ext0_wake_without_a_note_has_no_pin_rather_than_a_guess(self):
        a = load(Chip(reset_cause=DEEPSLEEP, wake_reason=EXT0, wake_pins=()))
        self.assertIsInstance(a.wake_alarm, a.pin.PinAlarm)
        self.assertIsNone(a.wake_alarm.pin)

    def test_an_ext0_wake_names_the_pin_from_the_note_and_its_level(self):
        low = load(Chip(reset_cause=DEEPSLEEP, wake_reason=EXT0, rtc=bytes([0] * 2047 + [0x80 | 22])))
        self.assertEqual(low.wake_alarm._number, 21)
        self.assertIs(low.wake_alarm.value, False)
        high = load(Chip(reset_cause=DEEPSLEEP, wake_reason=EXT0, rtc=bytes([0] * 2047 + [0x80 | 0x40 | 15])))
        self.assertEqual(high.wake_alarm._number, 14)
        self.assertIs(high.wake_alarm.value, True)

    def test_a_note_this_module_did_not_write_is_ignored(self):
        a = load(Chip(reset_cause=DEEPSLEEP, wake_reason=EXT0, rtc=bytes([0] * 2047 + [22])))
        self.assertIsNone(a.wake_alarm._number)

    def test_an_ext1_wake_ignores_the_note(self):
        a = load(Chip(reset_cause=DEEPSLEEP, wake_reason=EXT1, wake_pins=(17,), rtc=bytes([0] * 2047 + [0x80 | 22])))
        self.assertEqual(a.wake_alarm._number, 17)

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
    def test_it_is_two_kilobytes_less_the_pin_note_of_zeros_on_a_fresh_chip(self):
        a = load(Chip())
        self.assertEqual(len(a.sleep_memory), 2047)
        self.assertTrue(a.sleep_memory)
        self.assertEqual(a.sleep_memory[0], 0)
        self.assertEqual(a.sleep_memory[2046], 0)

    def test_the_pin_note_is_out_of_reach(self):
        a = load(Chip())
        with self.assertRaises(IndexError):
            a.sleep_memory[2047]
        with self.assertRaises(IndexError):
            a.sleep_memory[2047] = 1
        a.sleep_memory[2046:] = bytes(1)
        self.assertEqual(len(a.sleep_memory[0:5000]), 2047)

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
        self.assertEqual(a.sleep_memory[2045:], bytearray(2))
        self.assertEqual(a.sleep_memory[-1], 0)
        a.sleep_memory[-1] = 7
        self.assertEqual(a.sleep_memory[2046], 7)

    def test_the_checks_match_circuitpythons(self):
        a = load(Chip())
        with self.assertRaises(IndexError):
            a.sleep_memory[2048]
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



class ClockReadTests(unittest.TestCase):
    def test_the_alarm_rebuilt_after_a_timer_deep_sleep_never_checks_the_past(self):
        # The clock moves on at every read, as the real one does; two reads used to disagree.
        a = load(Chip(reset_cause=DEEPSLEEP, wake_reason=TIMER), step=0.001)
        self.assertIsInstance(a.wake_alarm, a.time.TimeAlarm)
        self.assertEqual(a.wake_alarm.monotonic_time, 0.0)

    def test_an_alarm_for_the_epoch_second_now_is_not_in_the_past(self):
        a = load(Chip(), step=0.001)
        a.time.TimeAlarm(epoch_time=1_000_000)

    def test_a_ticks_only_clock_runs_on_past_its_wrap(self):
        chip = Chip()
        a = load(chip)
        period = 1 << 30
        ticks = [period - 1000]
        del a._time.monotonic
        a._time.ticks_ms = lambda: ticks[0]
        wake = a.time.TimeAlarm(monotonic_time=a._monotonic() + 10)
        ticks[0] = 4000  # 5 s later, after the counter wrapped
        a.light_sleep_until_alarms(wake)
        self.assertEqual(chip.calls("lightsleep"), [("lightsleep", 5000)])

    def test_a_ticks_only_clock_keeps_counting_across_a_wrap(self):
        a = load(Chip())
        del a._time.monotonic
        ticks = [(1 << 30) - 500]
        a._time.ticks_ms = lambda: ticks[0]
        first = a._monotonic()
        ticks[0] = 700
        self.assertAlmostEqual(a._monotonic() - first, 1.2)


class ChipFamilyTests(unittest.TestCase):
    NAMES = {
        "ESP32": "ESP32",
        "ESP32-D0WDQ6": "ESP32",
        "ESP32-D2WD": "ESP32",
        "ESP32-PICO-D4": "ESP32",
        "ESP32-PICO-V3-02": "ESP32",
        "ESP32-UNICORE": "ESP32",
        "ESP32-S2": "ESP32-S2",
        "ESP32-S2FN4R2": "ESP32-S2",
        "ESP32-S3": "ESP32-S3",
        "ESP32S3": "ESP32-S3",
        "ESP32-S3-FN8": "ESP32-S3",
        "ESP32-S3-PICO-1-N8R2": "ESP32-S3",
        "ESP32-S31": "ESP32-S31",
        "ESP32-C3": "ESP32-C3",
        "ESP32-C6": "ESP32-C6",
        "ESP32-H2": "ESP32-H2",
        "ESP32-P4": "ESP32-P4",
    }

    def test_every_name_a_board_reports_gives_its_family(self):
        a = load(Chip())
        for name, family in self.NAMES.items():
            with self.subTest(name=name), chip_named(name):
                self.assertEqual(a._chip(), family)

    def test_an_s31_is_not_an_s3_and_takes_the_raising_path(self):
        a = load(Chip())
        with chip_named("ESP32-S31"):
            with self.assertRaises(NotImplementedError):
                a.exit_and_deep_sleep_until_alarms(a.pin.PinAlarm(4, value=False, pull=True))

    def test_an_unknown_family_never_gets_the_original_esp32_rules(self):
        a = load(Chip())
        with chip_named("ESP32-C6"):
            self.assertNotEqual(a._chip(), "ESP32")
            self.assertNotIn(a._chip(), a._RTC_IO_BASE)


class MinimumVersionTests(unittest.TestCase):
    def test_an_esp32_without_wake_pins_names_micropython_1_29(self):
        chip = Chip()
        del chip.machine.wake_pins
        with self.assertRaisesRegex(ImportError, "1.29"):
            load(chip)

    def test_an_esp32_without_wake_on_gpio_names_micropython_1_29(self):
        chip = Chip()
        del chip.esp32.wake_on_gpio
        with self.assertRaisesRegex(ImportError, "1.29"):
            load(chip)

    def test_a_port_that_is_not_an_esp32_needs_neither(self):
        load(Chip(esp32=False))


class StaleWakeTests(unittest.TestCase):
    """A wake source left set by the program or an earlier sleep, with the chip refusing as the C does."""

    def start(self, **armed):
        chip = Chip(wake_reason=TIMER)
        chip.armed.update(armed)
        return chip, load(chip)

    def timer(self, a):
        return a.time.TimeAlarm(monotonic_time=101.0)

    def test_a_gpio_wake_left_set_does_not_stop_a_timer_sleep(self):
        chip, a = self.start(gpio=True)
        self.assertIsNotNone(a.light_sleep_until_alarms(self.timer(a)))
        self.assertFalse(chip.armed["gpio"])

    def test_an_ext0_wake_left_set_does_not_stop_a_timer_sleep(self):
        chip, a = self.start(ext0=True)
        self.assertIsNotNone(a.light_sleep_until_alarms(self.timer(a)))
        self.assertFalse(chip.armed["ext0"])

    def test_an_ext0_and_a_gpio_wake_left_set_do_not_stop_a_deep_sleep(self):
        chip, a = self.start(ext0=True, gpio=True)
        with self.assertRaises(Slept):
            a.exit_and_deep_sleep_until_alarms(self.timer(a))
        self.assertFalse(chip.armed["ext0"] or chip.armed["gpio"])

    def test_a_touch_wake_the_program_set_stays_on_for_a_timer_sleep(self):
        chip, a = self.start(touch=True)
        self.assertIsNotNone(a.light_sleep_until_alarms(self.timer(a)))
        self.assertTrue(chip.armed["touch"])

    def test_a_ulp_wake_the_program_set_stays_on_for_a_timer_sleep(self):
        chip, a = self.start(ulp=True)
        self.assertIsNotNone(a.light_sleep_until_alarms(self.timer(a)))
        self.assertTrue(chip.armed["ulp"])

    def test_a_touch_wake_stops_a_pin_sleep_and_says_what_to_do(self):
        chip, a = self.start(touch=True)
        with self.assertRaisesRegex(ValueError, r"wake_on_touch\(False\)"):
            a.light_sleep_until_alarms(a.pin.PinAlarm(21, value=False))
        self.assertEqual(chip.calls("lightsleep"), [])
        self.assertTrue(chip.armed["touch"])

    def test_a_ulp_wake_stops_a_pin_sleep_and_says_what_to_do(self):
        chip, a = self.start(ulp=True)
        with self.assertRaisesRegex(ValueError, r"wake_on_ulp\(False\)"):
            a.light_sleep_until_alarms(a.pin.PinAlarm(21, value=False))
        self.assertEqual(chip.calls("lightsleep"), [])

    def test_a_touch_wake_stops_a_deep_sleep_on_ext0_and_says_what_to_do(self):
        chip, a = self.start(touch=True)
        with chip_named("ESP32-S3"), self.assertRaisesRegex(ValueError, r"wake_on_touch\(False\)"):
            a.exit_and_deep_sleep_until_alarms(a.pin.PinAlarm(21, value=False), a.pin.PinAlarm(14, value=True))
        self.assertEqual(chip.calls("deepsleep"), [])

    def test_a_ulp_wake_does_not_stop_a_deep_sleep_on_ext1(self):
        chip, a = self.start(ulp=True)
        with self.assertRaises(Slept):
            a.exit_and_deep_sleep_until_alarms(a.pin.PinAlarm(14, value=True))
        self.assertEqual(chip.calls("wake_on_ext1")[-1][2], {"pins": (14,), "level": "any-high"})

    def test_a_light_sleep_that_fails_while_arming_leaves_no_pin_wake(self):
        chip, a = self.start()

        def break_it(*args, **kwargs):
            raise RuntimeError("arming broke")

        chip.machine.lightsleep = break_it
        with self.assertRaises(RuntimeError):
            a.light_sleep_until_alarms(a.pin.PinAlarm(21, value=False))
        self.assertFalse(chip.armed["gpio"])

    def test_a_deep_sleep_that_fails_while_arming_leaves_no_pin_wake(self):
        chip, a = self.start()
        original = a._esp32.wake_on_ext1

        def arm_then_break(*args, **kwargs):
            original(*args, **kwargs)
            raise RuntimeError("arming broke")

        a._esp32.wake_on_ext1 = lambda **kwargs: arm_then_break(**kwargs) if kwargs["pins"] else original(**kwargs)
        with chip_named("ESP32-S3"), self.assertRaises(RuntimeError):
            a.exit_and_deep_sleep_until_alarms(a.pin.PinAlarm(21, value=False), a.pin.PinAlarm(14, value=True))
        self.assertEqual(chip.calls("deepsleep"), [])
        self.assertFalse(chip.armed["ext0"] or chip.armed["ext1"] or chip.armed["gpio"])


class NoDeepSleepTests(unittest.TestCase):
    def test_a_port_with_no_deepsleep_says_so(self):
        chip = Chip(esp32=False)
        del chip.machine.deepsleep
        a = load(chip)
        with self.assertRaisesRegex(NotImplementedError, "machine.deepsleep"):
            a.exit_and_deep_sleep_until_alarms(a.time.TimeAlarm(monotonic_time=110.0))


if __name__ == "__main__":
    unittest.main()
