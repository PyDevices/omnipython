# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""``lib/alarm.py`` under real MicroPython, with stand-in ``machine`` and ``esp32``.

CPython lets a class build an instance without ``__init__`` (``cls.__new__``);
MicroPython has no ``__new__``, so a fault there shows only on a board or in
the unix port. Every check here runs in the unix port and prints ``ok NAME``.
"""

import unittest

from _mprun import LIB, need_micropython, run

SCRIPT = r'''
import sys

class Namespace:
    pass

TIMER, EXT0, EXT1, GPIO = 4, 2, 3, 7
SOFT, DEEPSLEEP = 5, 4
log = []

def fake_machine(reset_cause=SOFT, wake_reason=0, wake_pins=(), rtc=b"", esp32=True, wake_api=True):
    machine = Namespace()
    machine.DEEPSLEEP_RESET = DEEPSLEEP
    machine.reset_cause = lambda: reset_cause
    class Pin:
        IN, OUT, PULL_UP, PULL_DOWN = 1, 3, 2, 1
        def __init__(self, number, *args, **kwargs):
            self.number = number
        def id(self):
            return self.number
        def value(self):
            return 1
    machine.Pin = Pin
    class RTC:
        def memory(self, data=None):
            if data is None:
                return rtc
    machine.RTC = RTC
    machine.lightsleep = lambda *args: log.append(("lightsleep",) + args)
    def deepsleep(*args):
        log.append(("deepsleep",) + args)
        raise SystemExit
    machine.deepsleep = deepsleep
    machine.mem32 = {}
    if esp32:
        machine.wake_reason = lambda: wake_reason
        machine.TIMER_WAKE, machine.EXT0_WAKE, machine.EXT1_WAKE = TIMER, EXT0, EXT1
        if wake_api:
            machine.wake_pins = lambda: wake_pins
        module = Namespace()
        module.WAKEUP_ALL_LOW, module.WAKEUP_ANY_HIGH = "all-low", "any-high"
        # What is switched on, with the refusals ports/esp32/modesp32.c makes.
        module.armed = armed = {"touch": False, "ulp": False, "gpio": False, "ext0": False, "ext1": False}
        def refuse(*names):
            for each in names:
                if armed[each]:
                    raise ValueError("no resources")
        def wake_on_touch(wake):
            log.append(("wake_on_touch", (wake,), {}))
            refuse("ext0", "gpio")
            armed["touch"] = bool(wake)
        def wake_on_ulp(wake):
            log.append(("wake_on_ulp", (wake,), {}))
            refuse("ext0", "gpio")
            armed["ulp"] = bool(wake)
        def wake_on_gpio(pins=None, level=False):
            log.append(("wake_on_gpio", (), {"pins": pins, "level": level}))
            refuse("ulp", "touch")
            armed["gpio"] = bool(pins)
        def wake_on_ext0(pin=None, level=False):
            log.append(("wake_on_ext0", (), {"pin": pin, "level": level}))
            refuse("touch")
            armed["ext0"] = pin is not None
        def wake_on_ext1(pins=None, level=False):
            log.append(("wake_on_ext1", (), {"pins": pins, "level": level}))
            armed["ext1"] = bool(pins)
        module.wake_on_touch, module.wake_on_ulp = wake_on_touch, wake_on_ulp
        module.wake_on_ext0, module.wake_on_ext1 = wake_on_ext0, wake_on_ext1
        if wake_api:
            module.wake_on_gpio = wake_on_gpio
        sys.modules["esp32"] = module
    else:
        sys.modules["esp32"] = None
    return machine

class Clock:
    """A clock that moves on at every read, as the real one does."""
    def __init__(self, now=100.0, step=0.001, ticks=None):
        self.now = now
        self.step = step
        self.ticks = ticks
        self.epoch = 1000000
        if ticks is None:
            self.monotonic = self._monotonic
        else:
            self.ticks_ms = self._ticks_ms
    def _monotonic(self):
        value = self.now
        self.now += self.step
        return value
    def _ticks_ms(self):
        return self.ticks
    def time(self):
        return self.epoch
    def sleep_ms(self, ms):
        log.append(("sleep_ms", ms))

def load(machine, clock=None):
    sys.modules["machine"] = machine
    sys.modules["time"] = clock or Clock()
    sys.modules.pop("alarm", None)
    import alarm
    return alarm

def ok(name):
    print("ok", name)

# every way the board can have woken, as import sees it
alarm = load(fake_machine(reset_cause=1))
assert alarm.wake_alarm is None
ok("power-on: no wake alarm")
alarm = load(fake_machine(reset_cause=SOFT, wake_reason=TIMER))
assert alarm.wake_alarm is None
ok("soft reset: no wake alarm")
alarm = load(fake_machine(reset_cause=DEEPSLEEP, wake_reason=0))
assert alarm.wake_alarm is None
ok("deep sleep with no known cause: no wake alarm")
alarm = load(fake_machine(reset_cause=DEEPSLEEP, wake_reason=TIMER))
assert isinstance(alarm.wake_alarm, alarm.time.TimeAlarm), alarm.wake_alarm
assert alarm.wake_alarm.monotonic_time == 0.0
ok("timer wake: a TimeAlarm")
alarm = load(fake_machine(reset_cause=DEEPSLEEP, wake_reason=EXT1, wake_pins=(17,)))
assert isinstance(alarm.wake_alarm, alarm.pin.PinAlarm) and alarm.wake_alarm.pin.id() == 17
ok("ext1 wake: a PinAlarm naming its pin")
alarm = load(fake_machine(reset_cause=DEEPSLEEP, wake_reason=GPIO, wake_pins=(21,)))
assert isinstance(alarm.wake_alarm, alarm.pin.PinAlarm) and alarm.wake_alarm.pin.id() == 21
ok("GPIO wake: a PinAlarm naming its pin")
note = bytes(2047) + bytes([0x80 | 0x40 | 15])
alarm = load(fake_machine(reset_cause=DEEPSLEEP, wake_reason=EXT0, rtc=note))
assert alarm.wake_alarm.pin.id() == 14 and alarm.wake_alarm.value is True, (alarm.wake_alarm.value)
ok("ext0 wake: the pin from the note")
alarm = load(fake_machine(reset_cause=DEEPSLEEP, wake_reason=EXT0))
assert isinstance(alarm.wake_alarm, alarm.pin.PinAlarm) and alarm.wake_alarm.pin is None
ok("ext0 wake with no note: a PinAlarm that can't name its pin")

# old firmware
for missing in ("machine", "esp32"):
    machine = fake_machine(wake_api=False)
    try:
        load(machine)
    except ImportError as error:
        assert "1.29" in str(error), error
    else:
        raise AssertionError("an ESP32 without wake_pins imported")
ok("old firmware: ImportError naming 1.29")
alarm = load(fake_machine(esp32=False))
ok("a port that is not an ESP32 imports")

# the family from every name a board reports
alarm = load(fake_machine())
class Implementation:
    name = "micropython"
real = alarm.sys
class Sys:
    pass
for name, family in (
    ("ESP32", "ESP32"), ("ESP32-D0WDQ6", "ESP32"), ("ESP32-D2WD", "ESP32"), ("ESP32-PICO-D4", "ESP32"),
    ("ESP32-PICO-V3-02", "ESP32"), ("ESP32-UNICORE", "ESP32"), ("ESP32-S2", "ESP32-S2"),
    ("ESP32-S2FN4R2", "ESP32-S2"), ("ESP32-S3", "ESP32-S3"), ("ESP32S3", "ESP32-S3"),
    ("ESP32-S3-FN8", "ESP32-S3"), ("ESP32-S3-PICO-1-N8R2", "ESP32-S3"), ("ESP32-S31", "ESP32-S31"),
    ("ESP32-C3", "ESP32-C3"), ("ESP32-C6", "ESP32-C6"), ("ESP32-H2", "ESP32-H2"), ("ESP32-P4", "ESP32-P4"),
):
    fake = Sys()
    fake.implementation = Namespace()
    fake.implementation._machine = "Some board with " + name
    alarm.sys = fake
    assert alarm._chip() == family, (name, alarm._chip())
alarm.sys = real
ok("_chip gives the family for every name")

# a TimeAlarm: both ways of giving the time, and the past
alarm = load(fake_machine(), Clock(now=100.0, step=0.0))
assert alarm.time.TimeAlarm(monotonic_time=105.5).monotonic_time == 105.5
assert alarm.time.TimeAlarm(epoch_time=1000010).monotonic_time == 110.0
for bad in ({"monotonic_time": 99.0}, {}, {"monotonic_time": 101.0, "epoch_time": 1000001}):
    try:
        alarm.time.TimeAlarm(**bad)
    except ValueError:
        pass
    else:
        raise AssertionError(bad)
ok("TimeAlarm: both forms, and the past is refused")

# sleeps
alarm = load(fake_machine(wake_reason=TIMER), Clock(now=100.0, step=0.0))
wake = alarm.time.TimeAlarm(monotonic_time=102.5)
assert alarm.light_sleep_until_alarms(wake) is wake
assert ("lightsleep", 2500) in log, log
assert alarm.wake_alarm is wake
ok("a time alarm light sleep")
del log[:]
alarm = load(fake_machine(wake_reason=GPIO, wake_pins=(21,)), Clock(now=100.0, step=0.0))
pinned = alarm.pin.PinAlarm(21, value=False, pull=True)
assert alarm.light_sleep_until_alarms(pinned) is pinned
assert any(entry[0] == "wake_on_gpio" for entry in log), log
ok("a pin alarm light sleep")
del log[:]
alarm = load(fake_machine(), Clock(now=100.0, step=0.0))
try:
    alarm.exit_and_deep_sleep_until_alarms(alarm.time.TimeAlarm(monotonic_time=110.0))
except SystemExit:
    pass
assert ("deepsleep", 10000) in log, log
ok("a time alarm deep sleep")
alarm.sleep_memory[0] = 7
assert alarm.sleep_memory[0] == 7 and len(alarm.sleep_memory) == 2047
ok("sleep_memory")

# a wake the program or an earlier sleep left set, with the chip refusing as the C does
for stale in ("gpio", "ext0"):
    machine = fake_machine(wake_reason=TIMER)
    sys.modules["esp32"].armed[stale] = True
    alarm = load(machine, Clock(now=100.0, step=0.0))
    assert alarm.light_sleep_until_alarms(alarm.time.TimeAlarm(monotonic_time=101.0)) is not None
    assert not sys.modules["esp32"].armed[stale]
ok("a gpio or ext0 wake left set does not stop a timer sleep")
for program_set in ("touch", "ulp"):
    machine = fake_machine(wake_reason=TIMER)
    sys.modules["esp32"].armed[program_set] = True
    alarm = load(machine, Clock(now=100.0, step=0.0))
    assert alarm.light_sleep_until_alarms(alarm.time.TimeAlarm(monotonic_time=101.0)) is not None
    assert sys.modules["esp32"].armed[program_set]
    try:
        alarm.light_sleep_until_alarms(alarm.pin.PinAlarm(21, value=False))
    except ValueError as error:
        assert "wake_on_" + program_set + "(False)" in str(error), error
    else:
        raise AssertionError("a pin sleep went ahead beside " + program_set)
ok("a touch or ULP wake stays on for a timer sleep and stops a pin sleep, saying what to do")
machine = fake_machine()
del machine.deepsleep
alarm = load(machine)
try:
    alarm.exit_and_deep_sleep_until_alarms(alarm.time.TimeAlarm(monotonic_time=200.0))
except NotImplementedError as error:
    assert "machine.deepsleep" in str(error)
else:
    raise AssertionError("deep sleep without machine.deepsleep")
ok("a port with no deepsleep says so")

# the tick counter wrapping, as it does after 12.4 days
period = 1 << 30
clock = Clock(ticks=period - 1000)
alarm = load(fake_machine(), clock)
first = alarm._monotonic()
wake = alarm.time.TimeAlarm(monotonic_time=first + 10)
clock.ticks = 4000
del log[:]
alarm.light_sleep_until_alarms(wake)
assert ("lightsleep", 5000) in log, log
ok("an alarm made before the tick wrap sleeps the right time after it")
'''


class AlarmOnMicroPython(unittest.TestCase):
    def test_alarm_runs_under_micropython(self):
        interpreter = need_micropython(self)
        result = run([interpreter, "-c", SCRIPT], env={"MICROPYPATH": str(LIB) + ":.frozen:/usr/lib/micropython"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for name in (
            "timer wake: a TimeAlarm",
            "old firmware: ImportError naming 1.29",
            "_chip gives the family for every name",
            "an alarm made before the tick wrap sleeps the right time after it",
            "a gpio or ext0 wake left set does not stop a timer sleep",
            "a touch or ULP wake stays on for a timer sleep and stops a pin sleep, saying what to do",
            "a port with no deepsleep says so",
        ):
            self.assertIn("ok " + name, result.stdout)


if __name__ == "__main__":
    unittest.main()
