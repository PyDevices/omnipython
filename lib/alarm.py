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
* **ESP32 family** (MicroPython 1.29 or newer; older firmware raises an
  ``ImportError`` that says so): a `TimeAlarm` and any number of `PinAlarm` objects, in light
  sleep and deep sleep. Light sleep wakes on one level at a time. Deep sleep
  wakes through ``esp32.wake_on_ext1`` and ``wake_on_ext0``, so a pin must be
  an RTC pin and ``wake_alarm`` says which pin fired.
* **Other ports:** a `TimeAlarm` through ``machine.lightsleep`` and
  ``machine.deepsleep``. A `PinAlarm` raises ``NotImplementedError``, because
  ``machine`` has no portable pin wake.
* Anything a chip can't do raises. No alarm is ever dropped quietly.
* Each sleep clears the gpio, ext0 and ext1 wakes an earlier sleep or program
  left set. A touch or ULP wake you turned on yourself stays on, and the chip
  can't wake on a gpio or ext0 pin beside it. A light sleep on a pin, and a
  deep sleep that wakes through ext0, then raise a ``ValueError`` that says to
  turn them off with ``esp32.wake_on_touch(False)`` and
  ``esp32.wake_on_ulp(False)``. A sleep on a time alone, and a deep sleep whose
  pins all wake through ext1, go ahead.

How it differs from CircuitPython
---------------------------------
* ``PinAlarm`` takes a ``machine.Pin`` or a GPIO number, as well as the
  ``microcontroller.Pin`` that ``boarddev.pin()`` returns on CircuitPython.
  ``value`` is keyword-only, as there.
* ``PinAlarm(pull=True)`` pulls the pin up for a low level and down for a high
  one. In deep sleep it sets the RTC pad's own pull, which the chip keeps
  while asleep: through the pad registers on the ESP32-S2 and ESP32-S3, and
  through ``machine.Pin`` on the original ESP32. Other chips raise
  ``NotImplementedError``. With ``pull=False`` the pads of a deep sleep are
  set to no pull, so a pull left on by an earlier program can't hold the pin.
* Light sleep wakes on one level at a time: every `PinAlarm` in a call has the
  same ``value``.
* Deep sleep takes pins of both levels on the original ESP32 (one low pin and
  any number of high ones) and on the ESP32-S2 and ESP32-S3 (any number at one
  level, and one at the other). Other chips take one level. The original
  ESP32 can't wake on any one of several low pins, so it takes one.
* ``wake_alarm`` after a deep sleep names the pin that woke the board, and
  knows its ``value`` only for a pin that woke through ``ext0``.
* A light sleep stops the ESP32-S3's native USB port; this module starts it
  again afterwards, so the serial console comes back. See "Native USB" below.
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
* ``sleep_memory`` is the RTC's 2048 bytes less one, which this module keeps
  for the pin that woke the board. It is the same storage as
  ``machine.RTC().memory()``, so the two don't mix.

Native USB
----------
A light sleep on an ESP32-S3 stops its native USB port (TinyUSB). The computer
closes the serial console, and the board's side doesn't come back by itself:
the console stays silent until the board resets. Starting USB again from
Python does bring it back, so after a light sleep this module sets
``machine.USBDevice().builtin_driver`` to ``BUILTIN_DEFAULT`` and calls
``active(True)``, as long as nothing configured USB before the sleep. A
program already holding the connection must open the port again, because the
old connection is gone. Set ``alarm.restore_usb = False`` to leave USB alone.
This was tried on a TinyUSB console only. A board that uses the chip's
USB-Serial-JTAG port as its console has no ``machine.USBDevice``; ESP-IDF's
source turns that port's pads off for a light sleep and back on after it,
so it should reconnect without help, but it will disappear from the computer
for the length of the sleep. That case hasn't been run. A 20 s light sleep
left Wi-Fi associated with its address. Deep sleep restarts the board, which
starts USB again as it does at any reset.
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
if _ESP32 and not (hasattr(machine, "wake_pins") and hasattr(_esp32, "wake_on_gpio")):
    raise ImportError("alarm needs MicroPython 1.29 or newer on an ESP32: this firmware has no machine.wake_pins")
_GPIO_WAKE = 7  # ESP-IDF's cause for a light-sleep pin wake; machine has no name for it
_RTC_MEMORY_LENGTH = 2048  # what RTC().memory() holds on an ESP32
_SLEEP_MEMORY_LENGTH = _RTC_MEMORY_LENGTH - 1  # the last byte remembers the ext0 pin
_EXT0_KNOWN = 0x80  # in that byte: this module wrote it
_EXT0_HIGH = 0x40  # in that byte: the pin wakes on high; the low six bits are the GPIO number plus one
_RTC_PAD_BASE = 0x84  # offset of the first RTC pad register from the RTC IO base
# RTC IO base address by chip. On the ESP32-S2 and ESP32-S3 the register for
# GPIO n, 0 to 21, is base + 0x84 + 4 * n; bit 27 is its pull-up, bit 28 its pull-down.
_RTC_IO_BASE = {"ESP32-S2": 0x3F408400, "ESP32-S3": 0x60008400}
_RTC_PAD_COUNT = 22
_PULL_UP_BIT = 1 << 27
_PULL_DOWN_BIT = 1 << 28


_TICKS_PERIOD = 1 << 30  # ``time.ticks_ms`` wraps here, after 12.4 days
_ticks = None  # the last tick reading, and the running total of milliseconds up to it
_ticks_total = 0


def _monotonic():
    """Seconds on the clock a `TimeAlarm` counts on: ``time.monotonic``, or the tick counter.

    The tick counter wraps every 12.4 days, so this keeps a running total of
    it. That stays right as long as something calls it at least once in
    12.4 days, which every alarm and every sleep does.
    """
    global _ticks, _ticks_total
    clock = getattr(_time, "monotonic", None)
    if clock is not None:
        return clock()
    tick = _time.ticks_ms()
    if _ticks is None:
        _ticks_total = tick
    else:
        _ticks_total += (tick - _ticks) % _TICKS_PERIOD
    _ticks = tick
    return _ticks_total / 1000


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


def _chip():
    """The chip's family from the board's description: ``"ESP32"``, ``"ESP32-S3"``, ``"ESP32-S31"`` and so on.

    Boards report the part, such as ``ESP32-PICO-D4`` or ``ESP32-S3-FN8``. A
    family is a letter of S, C, H or P and all the digits after it; anything
    else after ``ESP32`` is the original ESP32. A name that isn't an ESP32 comes back as it is.
    """
    name = getattr(sys.implementation, "_machine", "").split(" with ")[-1].strip()
    if not name.startswith("ESP32"):
        return name
    rest = name[5:]
    if rest.startswith("-"):
        rest = rest[1:]
    if rest[:1] in ("S", "C", "H", "P") and rest[1:2] in ("1", "2", "3", "4", "5", "6", "7", "8", "9"):
        digits = 1
        while rest[digits : digits + 1].isdigit():
            digits += 1
        return "ESP32-" + rest[:digits]
    return "ESP32"


def _input_only(number):
    """Whether GPIO *number* can only be an input: 34 to 39 on the original ESP32."""
    return _chip() == "ESP32" and 34 <= number <= 39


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


class _TimerWake(TimeAlarm):
    """The alarm that ended a deep sleep: a `TimeAlarm` whose time has gone, so it skips the past-time check."""

    def __init__(self):
        self._monotonic_time = 0.0


class PinAlarm:
    """Wake when a pin is at a level.

    Args:
        pin: A ``machine.Pin`` or a GPIO number; ``boarddev.pin()`` gives one
            both interpreters take.
        value: The level that wakes the board, `True` for high.
        edge: Must be `False`: a wake is always on a level.
        pull: Turn on a pull-up for a low level, or a pull-down for a high
            one, while asleep. On a chip this module doesn't know, deep sleep
            raises ``NotImplementedError`` for it.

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


def _checked(index):
    """*index* as a position in ``sleep_memory``, counting from the end if negative."""
    if index < 0:
        index += _SLEEP_MEMORY_LENGTH
    if not 0 <= index < _SLEEP_MEMORY_LENGTH:
        raise IndexError("sleep_memory index out of range")
    return index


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
            data.extend(bytes(max(0, _RTC_MEMORY_LENGTH - len(data))))
            self._data = data
        return self._data

    def __len__(self):
        return _SLEEP_MEMORY_LENGTH if _ESP32 else 0

    def __bool__(self):
        return len(self) != 0

    def __getitem__(self, index):
        data = self._load()
        if isinstance(index, slice):
            start, stop = _span(index, _SLEEP_MEMORY_LENGTH)
            return bytearray(data[start:stop])
        return data[_checked(index)]

    def __setitem__(self, index, value):
        data = self._load()
        if isinstance(index, slice):
            start, stop = _span(index, _SLEEP_MEMORY_LENGTH)
            if not isinstance(value, (bytes, bytearray)):
                raise NotImplementedError("array/bytes required on right side")
            if len(value) != stop - start:
                raise ValueError("Slice and value different lengths.")
            data[start:stop] = value
        else:
            if not 0 <= value <= 255:
                raise ValueError("bytes must be in range(0, 256)")
            data[_checked(index)] = value
        machine.RTC().memory(bytes(data))


sleep_memory = SleepMemory()


def _plan(alarms, deep):
    """Check *alarms* and sort them: ``(time alarm or None, pin alarms)``."""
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
    if pins and not _ESP32:
        raise NotImplementedError("PinAlarm: this port has no pin wake through machine; only TimeAlarm works")
    if not deep and len({each.value for each in pins}) > 1:
        raise ValueError("Every alarm.pin alarm in one sleep must have the same value: the chip wakes on one level at a time")
    if deep and any(each._pull for each in pins) and _chip() not in _RTC_IO_BASE and _chip() != "ESP32":
        raise NotImplementedError("PinAlarm(pull=True) in deep sleep: this chip's RTC pad pull isn't known to this module")
    return timer, pins


def _split_deep(pins):
    """Which pins wake through ext1 and which one through ext0: ``(ext1 pins, ext1 level, ext0 pin)``."""
    highs = [each for each in pins if each.value]
    lows = [each for each in pins if not each.value]
    chip = _chip()
    if chip == "ESP32":
        # ext1 here wakes only when ALL its pins are low, so a low pin goes to ext0.
        if len(lows) > 1:
            raise ValueError("Can only alarm on one low pin from deep sleep.")
        return highs, True, (lows[0] if lows else None)
    if not highs or not lows:
        return pins, bool(highs), None
    if chip not in _RTC_IO_BASE or not hasattr(_esp32, "wake_on_ext0"):
        raise ValueError("Every alarm.pin alarm in one deep sleep must have the same value on this chip")
    # ext1 wakes on any of its pins: give it the bigger group, and ext0 the one left over.
    if len(highs) >= len(lows):
        ext1, level, rest = highs, True, lows
    else:
        ext1, level, rest = lows, False, highs
    if len(rest) > 1:
        raise ValueError("Can only alarm on one pin at the opposite value from deep sleep.")
    return ext1, level, rest[0]


def _set_rtc_pulls(pins):
    """Set each RTC pad's own pull to what its alarm asked for, none if it asked for none.

    The chip keeps these through deep sleep; the pull ``machine.Pin`` sets on
    an ESP32-S2 or ESP32-S3 isn't one of them.
    """
    base = _RTC_IO_BASE.get(_chip())
    if base is None:
        return
    for each in pins:
        if each._number >= _RTC_PAD_COUNT:
            raise ValueError("GPIO%d is not an RTC pin, so it can't wake deep sleep" % each._number)
        reg = base + _RTC_PAD_BASE + 4 * each._number
        value = machine.mem32[reg] & ~(_PULL_UP_BIT | _PULL_DOWN_BIT)
        if each._pull:
            value |= _PULL_DOWN_BIT if each.value else _PULL_UP_BIT
        machine.mem32[reg] = value


# The longest remaining time at which a refused light sleep still counts as "the time alarm is due":
# the ESP32-S3 won't start a light sleep shorter than about 10 ms, and says so with -258 or -259.
_SHORT_SLEEP_MS = 20
_SLEEP_TOO_SHORT = -258  # ESP_ERR_INVALID_ARG, as the chip reports a sleep it won't start


def _delay_ms(timer):
    """Milliseconds until *timer*, never negative; `None` without one."""
    if timer is None:
        return None
    return max(0, int((timer.monotonic_time - _monotonic()) * 1000 + 0.5))


restore_usb = True
"""Whether a light sleep brings back the native USB console it stopped. See "Native USB"."""


_SLEEP_REJECT = -259  # ESP_ERR_SLEEP_REJECT, which MicroPython raises as an OSError


def _light_sleep(ms):
    """``machine.lightsleep``, then the USB console back if the sleep took it."""
    device = machine.USBDevice() if restore_usb and _ESP32 and hasattr(machine, "USBDevice") else None
    # Only a port nothing configured is restored: a program that set USB up itself keeps it.
    untouched = device is not None and not device.active() and hasattr(machine.USBDevice, "BUILTIN_DEFAULT")
    try:
        if ms is None:
            machine.lightsleep()
        else:
            machine.lightsleep(ms)
    finally:
        # A refused sleep can have stopped USB as well.
        if untouched:
            device.builtin_driver = machine.USBDevice.BUILTIN_DEFAULT
            device.active(True)


_TOUCH_OR_ULP_ON = (
    "esp32.wake_on_touch or esp32.wake_on_ulp is on, and the chip can't wake on a pin while either is: "
    "call esp32.wake_on_touch(False) and esp32.wake_on_ulp(False) first"
)


def _clear_wake_sources():
    """Forget the pin wakes an earlier sleep set: the port keeps them until told otherwise.

    MicroPython refuses to change a gpio or ext0 wake while a touch or ULP
    wake is on, even to clear it ("no resources"), and the other way round.
    So the touch and ULP wakes are never touched here: they are the program's
    own, and a gpio or ext0 wake can't be set beside them. Returns the wakes
    that couldn't be cleared because one of them is on, ``"gpio"`` and
    ``"ext0"``; `_need_pin_wake` says so when a sleep needs one.
    """
    blocked = []
    if hasattr(_esp32, "wake_on_ext1"):
        _esp32.wake_on_ext1(pins=(), level=_esp32.WAKEUP_ALL_LOW)
    try:
        _esp32.wake_on_gpio(pins=(), level=False)
    except ValueError:
        blocked.append("gpio")
    if hasattr(_esp32, "wake_on_ext0"):
        try:
            _esp32.wake_on_ext0(pin=None, level=_esp32.WAKEUP_ALL_LOW)
        except ValueError:
            blocked.append("ext0")
    return blocked


def _need_pin_wake(blocked, *names):
    """Raise, with what to do, if a sleep needs a wake that a touch or ULP wake blocks."""
    for name in names:
        if name in blocked:
            raise ValueError(_TOUCH_OR_ULP_ON)


def _disarm():
    """Leave no pin wake set after a sleep that failed while it was being armed."""
    try:
        _clear_wake_sources()
    except ValueError:
        pass


def _watch_pins(pins, deep=False):
    """The ``machine.Pin`` for each alarm, with a pull where one was asked for.

    ``hold=False`` lets go of a pad an earlier sleep left held, or the pad
    keeps its old level.
    """
    watched = []
    for each in pins:
        if each._pull:
            pull = machine.Pin.PULL_DOWN if each.value else machine.Pin.PULL_UP
            watched.append(machine.Pin(each._number, machine.Pin.IN, pull, hold=False))
        elif deep:
            # No pull asked for: clear one an earlier program left on.
            watched.append(machine.Pin(each._number, machine.Pin.IN, None, hold=False))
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
    timer, pins = _plan(alarms, False)
    level = pins[0].value if pins else None
    ms = _delay_ms(timer)
    if ms == 0:
        # Already due, as CircuitPython does: return it. machine.lightsleep(0) is refused by the chip.
        wake_alarm = timer
        return timer
    if not _ESP32:
        if not hasattr(machine, "lightsleep"):
            raise NotImplementedError("light sleep: this port has no machine.lightsleep")
        _light_sleep(ms)
        wake_alarm = timer
        return timer
    blocked = _clear_wake_sources()
    if pins:
        _need_pin_wake(blocked, "gpio")
    watched = _watch_pins(pins)
    try:
        if watched:
            _esp32.wake_on_gpio(pins=tuple(watched), level=level)
        try:
            _light_sleep(ms)
            reason = machine.wake_reason()
        except OSError as error:
            # The chip refuses a sleep when a watched pin is already at its
            # wake level (ESP_ERR_SLEEP_REJECT): that alarm has fired.
            code = error.args[0] if error.args else None
            if code not in (_SLEEP_REJECT, _SLEEP_TOO_SHORT):
                raise
            fired = [each for each in pins if bool(machine.Pin(each._number).value()) == each.value]
            if fired and code == _SLEEP_REJECT:
                wake_alarm = fired[0]
                return fired[0]
            if timer is None or ms > _SHORT_SLEEP_MS:
                raise
            # A sleep too short to start: wait it out, and the time alarm has fired.
            _time.sleep_ms(ms)
            wake_alarm = timer
            return timer
    finally:
        # Left set, this would wake the next sleep too, or a deep sleep.
        if "gpio" not in blocked:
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
        ValueError: Two `TimeAlarm` objects, pin values this chip can't mix (see
            the module notes), or a pin that can't wake the board.
        NotImplementedError: ``preserve_dios``, ``pull=True`` on a chip whose
            RTC pull isn't known, or a pin alarm on a port that can't wake on one.
    """
    if len(preserve_dios) > 0:
        raise NotImplementedError("preserve_dios: MicroPython doesn't hold a pin's level through deep sleep")
    timer, pins = _plan(alarms, True)
    if not hasattr(machine, "deepsleep"):
        raise NotImplementedError("deep sleep: this port has no machine.deepsleep")
    ms = _delay_ms(timer)
    if _ESP32:
        ext1, level, ext0 = _split_deep(pins) if pins else ((), False, None)
        blocked = _clear_wake_sources()
        if ext0 is not None:
            _need_pin_wake(blocked, "ext0")
        if ext1 and not hasattr(_esp32, "wake_on_ext1"):
            _need_pin_wake(blocked, "gpio")
        remembered = 0
        watched = {}
        if pins:
            watched = dict(zip([each._number for each in pins], _watch_pins(pins, True)))
            _set_rtc_pulls(pins)
        try:
            if ext0 is not None:
                _esp32.wake_on_ext0(pin=watched[ext0._number], level=_esp32.WAKEUP_ANY_HIGH if ext0.value else _esp32.WAKEUP_ALL_LOW)
                remembered = _EXT0_KNOWN | (_EXT0_HIGH if ext0.value else 0) | (ext0._number + 1)
            if ext1 and hasattr(_esp32, "wake_on_ext1"):
                mode = _esp32.WAKEUP_ANY_HIGH if level else _esp32.WAKEUP_ALL_LOW
                _esp32.wake_on_ext1(pins=tuple(watched[each._number] for each in ext1), level=mode)
            elif ext1:
                _esp32.wake_on_gpio(pins=tuple(watched[each._number] for each in ext1), level=level)
            # ext0 doesn't say which pin woke the board, so leave a note for the next boot.
            data = sleep_memory._load()
            data[_SLEEP_MEMORY_LENGTH] = remembered
            machine.RTC().memory(bytes(data))
        except ValueError as error:
            _disarm()
            raise ValueError("a pin that wakes deep sleep must be an RTC pin: %s" % (error,)) from error
        except BaseException:
            _disarm()  # a sleep that fails while arming leaves nothing armed
            raise
    if ms is None:
        machine.deepsleep()
    else:
        # deepsleep(0) wakes at once; one millisecond keeps the wake reason a timer.
        machine.deepsleep(max(1, ms))


def _wake_alarm_after_deep_sleep():
    """What woke the board from deep sleep: an alarm of that kind, or `None`."""
    if not _ESP32 or machine.reset_cause() != machine.DEEPSLEEP_RESET:
        return None
    reason = machine.wake_reason()
    if reason == machine.TIMER_WAKE:
        return _TimerWake()
    if reason in (machine.EXT0_WAKE, machine.EXT1_WAKE, _GPIO_WAKE):
        woke = PinAlarm(0, value=False)
        woke._pin = woke._number = None
        woke._value = None
        numbers = machine.wake_pins()
        if numbers:
            woke._pin = woke._number = numbers[0]
        elif reason == machine.EXT0_WAKE:
            # ext0 doesn't say which pin; ``exit_and_deep_sleep_until_alarms`` left a note.
            note = bytes(machine.RTC().memory())[_SLEEP_MEMORY_LENGTH:]
            if note and note[0] & _EXT0_KNOWN and note[0] & 0x3F:
                woke._pin = woke._number = (note[0] & 0x3F) - 1
                woke._value = bool(note[0] & _EXT0_HIGH)
        return woke
    return None


wake_alarm = _wake_alarm_after_deep_sleep()
