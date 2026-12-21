# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""
``alarm`` for MicroPython: CircuitPython's sleep and wake API on ``machine``.

Code written for CircuitPython runs unchanged::

    import alarm
    import time

    wake = alarm.time.TimeAlarm(epoch_time=time.time() + 10)
    woke = alarm.light_sleep_until_alarms(wake)     # the alarm that fired
    alarm.exit_and_deep_sleep_until_alarms(wake)    # restarts the board on wake
    # ... after the restart, alarm.wake_alarm says what woke it

Name a pin once for both interpreters with ``boarddev.pin(21)``, which is a
``machine.Pin`` here and a ``microcontroller.Pin`` on CircuitPython, whose
``PinAlarm`` takes nothing else.

This file is self-contained on purpose, like ``wifi``: copy it to a board by hand
and it works. On CircuitPython the native ``alarm`` module is used instead, so
nothing here runs there.

What each port can do
---------------------
* **ESP32 family:** a `TimeAlarm` and any number of `PinAlarm` objects that wake
  on the same level, in light sleep and deep sleep. Deep sleep wakes through
  ``esp32.wake_on_ext1`` (a chip without it uses ``esp32.wake_on_gpio``), so
  the pin is an RTC pin and ``wake_alarm`` can say which pin fired.
* **Other ports:** a `TimeAlarm` through ``machine.lightsleep`` and
  ``machine.deepsleep``. A `PinAlarm` raises ``NotImplementedError``, because
  ``machine`` has no portable pin wake.
* Anything a chip can't do raises. No alarm is ever dropped quietly.

How it differs from CircuitPython
---------------------------------
* ``PinAlarm`` takes a ``machine.Pin`` or a GPIO number, as well as the
  ``microcontroller.Pin`` that ``boarddev.pin()`` returns on CircuitPython.
  ``value`` is keyword-only, as there.
* ``PinAlarm(pull=True)`` works in light sleep. In deep sleep it raises
  ``NotImplementedError``: the pull of an RTC pad isn't set through
  ``machine``, so wire an external pull or set the pad's register yourself.
* Light sleep wakes on one level at a time: every `PinAlarm` in a call has the
  same ``value``. Deep sleep on the ESP32 wakes on one low pin or several high
  ones.
* `TouchAlarm` raises ``NotImplementedError``: MicroPython's
  ``esp32.wake_on_touch`` sets no touch threshold, so a pad never reports a
  touch, and it can't be combined with a pin wake.
* ``preserve_dios`` must be empty: MicroPython doesn't hold a pin's level
  through deep sleep.
* ``time.monotonic`` isn't on most MicroPython firmware. Build a `TimeAlarm`
  from ``epoch_time=time.time() + seconds``, which works on both: only the
  distance from ``time.time()`` counts, so a port whose epoch is 2000 behaves
  like one whose epoch is 1970.
* After a deep sleep that a timer ended, ``wake_alarm.monotonic_time`` is 0.0,
  as it is on CircuitPython. Import ``alarm`` at the top of ``main.py``:
  ``wake_alarm`` is read once, at import, and a light sleep before that
  overwrites what the port remembers.
* ``sleep_memory`` is the RTC's 2048 bytes, the same storage as
  ``machine.RTC().memory()``, so the two don't mix.
"""

import sys

if sys.implementation.name == "circuitpython":
    # CircuitPython's own alarm module is native.  Finding this file instead
    # means the build has none, and the code below can't do its job.
    raise ImportError("no alarm: this CircuitPython build has no native alarm module")

import time as _time

import machine

try:
    import esp32 as _esp32
except ImportError:  # any port that isn't an ESP32
    _esp32 = None

_ESP32 = _esp32 is not None and hasattr(machine, "wake_reason")
_GPIO_WAKE = 7  # ESP-IDF's cause for a light-sleep pin wake; machine has no name for it
_SLEEP_MEMORY_LENGTH = 2048  # what RTC().memory() holds on an ESP32


def _monotonic():
    """Seconds on the clock a `TimeAlarm` counts on: ``time.monotonic``, or the tick counter."""
    clock = getattr(_time, "monotonic", None)
    if clock is not None:
        return clock()
    return _time.ticks_ms() / 1000


def _gpio_number(pin):
    """The GPIO number of *pin*: a number, or a ``machine.Pin``."""
    if isinstance(pin, int):
        return pin
    ident = getattr(pin, "id", None)
    if ident is not None:
        return ident() if callable(ident) else ident
    # MicroPython prints a pin as "Pin(21, mode=IN)", or "Pin(GPIO21, mode=IN)".
    text = repr(pin)
    if text.startswith("Pin("):
        head = text[4:].split(",")[0].split(")")[0]
        if head.startswith("GPIO"):
            head = head[4:]
        if head.isdigit():
            return int(head)
    raise TypeError("a pin is a GPIO number or a machine.Pin, not %r" % (pin,))


def _input_only(number):
    """Whether GPIO *number* can only be an input: 34 to 39 on the original ESP32."""
    return getattr(sys.implementation, "_machine", "").endswith("ESP32") and 34 <= number <= 39


class TimeAlarm:
    """Wake at a time.

    Args:
        monotonic_time: Seconds on the monotonic clock (``time.monotonic()``).
        epoch_time: Seconds since the epoch, an integer, as ``time.time()``
            counts. Give exactly one of the two.

    Raises:
        ValueError: Both or neither time was given, or the time has passed.
    """

    def __init__(self, *, monotonic_time=None, epoch_time=None):
        if (monotonic_time is None) == (epoch_time is None):
            raise ValueError("Supply one of monotonic_time or epoch_time")
        now = _monotonic()
        if epoch_time is not None:
            if not isinstance(epoch_time, int):
                raise TypeError("epoch_time must be an int, not %r" % (epoch_time,))
            monotonic_time = now + (epoch_time - _time.time())
        if monotonic_time < now:
            raise ValueError("Time is in the past.")
        self._monotonic_time = float(monotonic_time)

    @property
    def monotonic_time(self):
        """The time to wake, in seconds on the monotonic clock."""
        return self._monotonic_time


class PinAlarm:
    """Wake when a pin is at a level.

    Args:
        pin: A ``machine.Pin`` or a GPIO number; ``boarddev.pin()`` gives one
            both interpreters take.
        value: The level that wakes the board, `True` for high.
        edge: Must be `False`: a wake is always on a level.
        pull: Turn on a pull-up for a low level, or a pull-down for a high
            one, while asleep. Light sleep only.

    Raises:
        ValueError: ``edge`` is true, or ``pull`` is set on an input-only pin.
        TypeError: ``pin`` isn't a pin.
    """

    def __init__(self, pin, *, value, edge=False, pull=False):
        if edge:
            raise ValueError("Cannot wake on pin edge. Only level.")
        number = _gpio_number(pin)
        if pull and _input_only(number):
            raise ValueError("Cannot pull on input-only pin.")
        self._pin = pin
        self._number = number
        self._value = bool(value)
        self._pull = bool(pull)

    @property
    def pin(self):
        """The pin to watch, as it was given, or its ``machine.Pin`` for a number."""
        if isinstance(self._pin, int):
            return machine.Pin(self._pin)
        return self._pin

    @property
    def value(self):
        """The level that wakes: `True` is high. `None` on the alarm ``wake_alarm`` rebuilds after a deep sleep."""
        return self._value


class TouchAlarm:
    """Wake when a capacitive touch pad is touched. Not available on MicroPython.

    Raises:
        NotImplementedError: Always. ``esp32.wake_on_touch`` only switches the
            wake source on; it sets no touch threshold, so a pad never
            reports a touch.
    """

    def __init__(self, pin):
        raise NotImplementedError(
            "TouchAlarm: MicroPython's esp32.wake_on_touch sets no touch threshold, so a pad can't wake the board"
        )


class time:  # noqa: N801  (named for CircuitPython's alarm.time)
    """``alarm.time``: the time alarm."""

    TimeAlarm = TimeAlarm


class pin:  # noqa: N801
    """``alarm.pin``: the pin alarm."""

    PinAlarm = PinAlarm


class touch:  # noqa: N801
    """``alarm.touch``: the touch alarm."""

    TouchAlarm = TouchAlarm


def _span(index, length):
    """The ``(start, stop)`` of a step-1 slice of *length* bytes."""
    if index.step not in (None, 1):
        raise NotImplementedError("only slices with step=1 (aka None) are supported")
    start = 0 if index.start is None else index.start
    stop = length if index.stop is None else index.stop
    if start < 0:
        start = max(0, start + length)
    if stop < 0:
        stop = max(0, stop + length)
    start = min(start, length)
    stop = min(max(stop, start), length)
    return start, stop


class SleepMemory:
    """Bytes that survive deep sleep: index it, slice it, take its ``len()``.

    A power-on clears it.
    """

    def __init__(self):
        self._data = None

    def _load(self):
        if self._data is None:
            if not _ESP32:
                raise NotImplementedError("sleep_memory: this port has no memory that survives deep sleep")
            data = bytearray(machine.RTC().memory())
            # A fresh chip holds nothing: pad to the full size.
            data.extend(bytes(max(0, _SLEEP_MEMORY_LENGTH - len(data))))
            self._data = data
        return self._data

    def __len__(self):
        return len(self._load()) if _ESP32 else 0

    def __bool__(self):
        return len(self) != 0

    def __getitem__(self, index):
        data = self._load()
        if isinstance(index, slice):
            start, stop = _span(index, len(data))
            return bytearray(data[start:stop])
        return data[index]

    def __setitem__(self, index, value):
        data = self._load()
        if isinstance(index, slice):
            start, stop = _span(index, len(data))
            if not isinstance(value, (bytes, bytearray)):
                raise NotImplementedError("array/bytes required on right side")
            if len(value) != stop - start:
                raise ValueError("Slice and value different lengths.")
            data[start:stop] = value
        else:
            if not 0 <= value <= 255:
                raise ValueError("bytes must be in range(0, 256)")
            data[index] = value
        machine.RTC().memory(bytes(data))


sleep_memory = SleepMemory()


def _plan(alarms, deep):
    """Check *alarms* and sort them: ``(time alarm or None, pin alarms, level)``."""
    timer = None
    pins = []
    for each in alarms:
        if isinstance(each, TimeAlarm):
            if timer is not None:
                raise ValueError("Only one alarm.time alarm can be set.")
            timer = each
        elif isinstance(each, PinAlarm):
            pins.append(each)
        else:
            raise TypeError("Expected a kind of Alarm")
    levels = {each.value for each in pins}
    if len(levels) > 1:
        raise ValueError("Every alarm.pin alarm in one sleep must have the same value: the chip wakes on one level at a time")
    level = levels.pop() if levels else None
    if pins and not _ESP32:
        raise NotImplementedError("PinAlarm: this port has no pin wake through machine; only TimeAlarm works")
    if pins and deep:
        if any(each._pull for each in pins):
            raise NotImplementedError("PinAlarm(pull=True) in deep sleep: machine can't set an RTC pad's pull; use an external pull")
        if level is False and len(pins) > 1:
            raise ValueError("Can only alarm on one low pin from deep sleep.")
    return timer, pins, level


def _delay_ms(timer):
    """Milliseconds until *timer*, never negative; `None` without one."""
    if timer is None:
        return None
    return max(0, int((timer.monotonic_time - _monotonic()) * 1000 + 0.5))


def _clear_wake_sources():
    """Forget what an earlier sleep set: the port keeps it until told otherwise."""
    if hasattr(_esp32, "wake_on_touch"):
        _esp32.wake_on_touch(False)
    _esp32.wake_on_gpio(pins=(), level=False)
    if hasattr(_esp32, "wake_on_ext0"):
        _esp32.wake_on_ext0(pin=None, level=_esp32.WAKEUP_ALL_LOW)
    if hasattr(_esp32, "wake_on_ext1"):
        _esp32.wake_on_ext1(pins=(), level=_esp32.WAKEUP_ALL_LOW)


def _watch_pins(pins, level):
    """The ``machine.Pin`` for each alarm, with a pull where one was asked for.

    ``hold=False`` lets go of a pad an earlier sleep left held, or the pad
    keeps its old level.
    """
    watched = []
    for each in pins:
        if each._pull:
            pull = machine.Pin.PULL_DOWN if level else machine.Pin.PULL_UP
            watched.append(machine.Pin(each._number, machine.Pin.IN, pull, hold=False))
        else:
            watched.append(machine.Pin(each._number, machine.Pin.IN, hold=False))
    return watched


def _asserted(pins):
    """The `PinAlarm` whose pin woke the board, or `None` when that can't be told."""
    woke = machine.wake_pins()
    for each in pins:
        if each._number in woke:
            return each
    for each in pins:
        if bool(machine.Pin(each._number).value()) == each.value:
            return each
    # A pulse can end before the board reads the pin; with one pin armed, it was that one.
    return pins[0] if len(pins) == 1 else None


def light_sleep_until_alarms(*alarms):
    """Sleep until one of *alarms* fires and return it; the program carries on afterwards.

    The result is also kept in ``wake_alarm``. With no alarms, returns `None`
    at once.

    Args:
        *alarms: `TimeAlarm` and `PinAlarm` objects; at most one `TimeAlarm`,
            and every `PinAlarm` with the same ``value``.

    Returns:
        The alarm that woke the board, or `None` when that can't be told.

    Raises:
        TypeError: An argument isn't an alarm.
        ValueError: Two `TimeAlarm` objects, or `PinAlarm` objects with
            different values.
        NotImplementedError: A `PinAlarm` on a port that can't wake on a pin.
    """
    global wake_alarm
    if not alarms:
        return None
    timer, pins, level = _plan(alarms, False)
    ms = _delay_ms(timer)
    if not _ESP32:
        if not hasattr(machine, "lightsleep"):
            raise NotImplementedError("light sleep: this port has no machine.lightsleep")
        machine.lightsleep(ms)
        wake_alarm = timer
        return timer
    _clear_wake_sources()
    watched = _watch_pins(pins, level)
    try:
        if watched:
            _esp32.wake_on_gpio(pins=tuple(watched), level=level)
        if ms is None:
            machine.lightsleep()
        else:
            machine.lightsleep(ms)
        reason = machine.wake_reason()
    finally:
        # Left set, this would wake the next sleep too, or a deep sleep.
        _esp32.wake_on_gpio(pins=(), level=False)
    if reason == machine.TIMER_WAKE:
        found = timer
    elif pins:
        found = _asserted(pins)
    else:
        found = None
    wake_alarm = found
    return found


def exit_and_deep_sleep_until_alarms(*alarms, preserve_dios=()):
    """Deep sleep until one of *alarms* fires; the board restarts when it does.

    This doesn't return. After the restart ``wake_alarm`` says what woke the
    board, and ``sleep_memory`` still holds what was written to it.

    Args:
        *alarms: `TimeAlarm` and `PinAlarm` objects, as for
            `light_sleep_until_alarms`. A pin must be an RTC pin.
        preserve_dios: Must be empty on MicroPython.

    Raises:
        TypeError: An argument isn't an alarm.
        ValueError: Two `TimeAlarm` objects, `PinAlarm` objects with different
            values, more than one low pin, or a pin that can't wake the board.
        NotImplementedError: ``preserve_dios``, ``pull=True``, or a pin alarm on
            a port or chip that can't wake on one.
    """
    if len(preserve_dios) > 0:
        raise NotImplementedError("preserve_dios: MicroPython doesn't hold a pin's level through deep sleep")
    timer, pins, level = _plan(alarms, True)
    ms = _delay_ms(timer)
    if _ESP32:
        _clear_wake_sources()
        if pins:
            watched = _watch_pins(pins, level)
            try:
                if hasattr(_esp32, "wake_on_ext1"):
                    _esp32.wake_on_ext1(pins=tuple(watched), level=_esp32.WAKEUP_ANY_HIGH if level else _esp32.WAKEUP_ALL_LOW)
                else:
                    _esp32.wake_on_gpio(pins=tuple(watched), level=level)
            except ValueError as error:
                raise ValueError("a pin that wakes deep sleep must be an RTC pin: %s" % (error,)) from error
    if ms is None:
        machine.deepsleep()
    else:
        machine.deepsleep(ms)


def _wake_alarm_after_deep_sleep():
    """What woke the board from deep sleep: an alarm of that kind, or `None`."""
    if not _ESP32 or machine.reset_cause() != machine.DEEPSLEEP_RESET:
        return None
    reason = machine.wake_reason()
    if reason == machine.TIMER_WAKE:
        woke = TimeAlarm(monotonic_time=_monotonic())
        woke._monotonic_time = 0.0
        return woke
    if reason in (machine.EXT0_WAKE, machine.EXT1_WAKE, _GPIO_WAKE):
        numbers = machine.wake_pins()
        # ext0 doesn't say which pin; leave it unset rather than guess.
        woke = PinAlarm(0, value=False)
        woke._pin = woke._number = numbers[0] if numbers else None
        woke._value = None
        return woke
    return None


wake_alarm = _wake_alarm_after_deep_sleep()
