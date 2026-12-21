# Sleep and wake

A battery-powered board spends most of its time waiting. `alarm` is
CircuitPython's module for that: it puts the board to sleep, wakes it after a
time or when a pin changes, and tells you which one woke it. On CircuitPython
it's built in. On MicroPython, OmniPython's `alarm` has the same names, so one
program runs on both.

```python
import alarm
import time

wake = alarm.time.TimeAlarm(epoch_time=time.time() + 10)
alarm.light_sleep_until_alarms(wake)
print("ten seconds later")
```

On MicroPython, copy
[`alarm.py`](https://github.com/PyDevices/omnipython/blob/main/lib/alarm.py) to
the board; it's one self-contained file, and `mip` installs it. On an ESP32 it
needs MicroPython 1.29 or newer; older firmware raises an `ImportError` that
says so.

```python
import mip
mip.install("github:PyDevices/omnipython/lib/alarm.py")
```

To name pins the same way on both interpreters, the examples below use
`boarddev.pin()`. It comes with the firmware release that carries `alarm`. On
older firmware, pass a `machine.Pin(n)` on MicroPython, and the `board` pin on
CircuitPython (`board.BOOT`, say), wherever an example calls `pin(n)`.

This isn't the Alarms app, which rings at a time of day:
[`alarm`](../reference/circuitpython-apis.md#alarm) wakes the board itself.

## Sleep for a while

Make a `TimeAlarm` and sleep until it fires:

```python
import alarm
import time

wake = alarm.time.TimeAlarm(epoch_time=time.time() + 30)
alarm.light_sleep_until_alarms(wake)
```

Count from now with `epoch_time=time.time() + seconds`. CircuitPython also
takes `monotonic_time=time.monotonic() + seconds`, but MicroPython firmware
mostly has no `time.monotonic`, so `epoch_time` is the one that runs on both.
Only the distance from `time.time()` counts, so it doesn't matter whether the
board's clock is set. A `TimeAlarm` that has already fired is spent: sleeping on
it again returns at once, so make a new one for each sleep.

## Wake on a button

A `PinAlarm` wakes the board when a pin reaches a level. Name the pin with
`boarddev.pin()`, which gives a `machine.Pin` on MicroPython and a
`microcontroller.Pin` on CircuitPython, the one kind of pin each takes:

```python
import alarm
from boarddev import pin

button = alarm.pin.PinAlarm(pin(0), value=False, pull=True)
alarm.light_sleep_until_alarms(button)
```

`pin()` takes a GPIO number, as here, or on CircuitPython a name from `board`.
`value=False` wakes the board when the pin goes low, as a button to ground
does, and `pull=True` turns on the pin's own pull-up, so the button needs no
resistor. A pin that's already at its level ends the light sleep at once, and is
the alarm returned. Give a time alarm and a pin alarm together and the first to
fire wins; make a fresh `TimeAlarm` for the sleep:

```python
wake = alarm.time.TimeAlarm(epoch_time=time.time() + 30)
woke = alarm.light_sleep_until_alarms(wake, button)
```

For a deep sleep, an ESP32 can wake only on an RTC pin. Any other pin raises
a `ValueError` that says so.

On stock MicroPython, and on OmniPython firmware older than the release that
carries `alarm`, a pin that has once been armed for light sleep stays armed
until the power goes. If it later sits at its wake level, every light sleep that
wakes on a pin is refused with `OSError: -259`. Unplug the board, and its
battery if it has one, to clear it.

## Light sleep or deep sleep

`light_sleep_until_alarms()` pauses the program and returns when an alarm
fires, and the program carries on from the next line with its variables
intact. Use it when the board wakes often, or has to pick up where it
stopped. A 20 second light sleep on an ESP32-S3 left Wi-Fi joined, with its
address.

`exit_and_deep_sleep_until_alarms()` never returns. When an alarm fires, the
board restarts and the program runs again from the top with its memory empty.
Use it when the board sleeps for minutes or longer and can start over.

```python
alarm.exit_and_deep_sleep_until_alarms(wake, button)
```

How much a sleep saves depends on the interpreter. On a T-Watch S3 running
MicroPython from its battery, with Wi-Fi and the screen off, either sleep
drained the battery about a fifth as fast as staying awake, or less: staying
awake dropped it 79 to 95 mV an hour, and 45 minutes asleep dropped it 11 mV for
a light sleep and 4 to 6 mV for a deep one, at most 15 mV an hour. At that size
a light sleep and a deep sleep can't be told apart. On CircuitPython a light
sleep saved nothing measurable. These are battery volts, not current, so they
show the order of the saving, not a figure in mA.

Because a deep sleep restarts the program, save it as `main.py` on MicroPython
and as `code.py` on CircuitPython, or nothing runs after the restart.

CircuitPython on Espressif chips doesn't enter the chip's light sleep: it idles
until an alarm, which saves less. While USB is connected, it only simulates a
deep sleep, so the board keeps running and the console stays up. Unplug USB to
see a real deep sleep.

On CircuitPython, `exit_and_deep_sleep_until_alarms()` ends the program by
raising a `DeepSleepRequest` exception. It's a `BaseException`, so
`except Exception` lets it through, but a bare `except:` or
`except BaseException` catches the request, and the board never sleeps:

```python
try:
    alarm.exit_and_deep_sleep_until_alarms(wake)
except BaseException:  # catches the request too: the board stays awake
    pass
```

Leave the call outside any `try`, or catch only the errors you expect.

## What woke me

`light_sleep_until_alarms()` returns the alarm that fired. After a deep sleep
the program has restarted, so read `alarm.wake_alarm`. It's `None` after a
power-on or a reset, and the alarm that fired after a deep sleep:

```python
import alarm

woke = alarm.wake_alarm
if woke is None:
    print("first start")
elif isinstance(woke, alarm.time.TimeAlarm):
    print("the timer")
else:
    print("a pin:", woke.pin)
```

Put `import alarm` at the top of `main.py`. On MicroPython `wake_alarm` is read
once, as the module loads, and a light sleep before that would overwrite what
the chip remembers. After a deep sleep that a pin ended, MicroPython knows the
pin's `value` only when the pin woke the board through the chip's `ext0` wake.

## Keep a value through deep sleep

A deep sleep restarts the program, so its variables are gone.
`alarm.sleep_memory` is a few bytes that survive it. Index it, slice it or
take its `len()`, and write ints, `bytes` or a `bytearray`:

```python
import alarm

count = alarm.sleep_memory[0]
alarm.sleep_memory[0] = (count + 1) % 256
```

A power-on clears it, so the first value you read is 0. On MicroPython it
holds 2047 bytes, in the same RTC memory as `machine.RTC().memory()`, so use one
or the other, not both.

## Switch things off first

A board saves the most when little is left running, and a sleep doesn't turn
off what your program switched on. Before you sleep, stop the radio:

```python
import wifi

wifi.radio.enabled = False
```

Turn the screen's backlight off too: on an OmniPython display, that's
`display_drv.brightness = 0`. Do the same for whatever else your board powers on
its own: a speaker amplifier, a sensor, a status light.

## Example: the T-Watch S3

The LILYGO T-Watch S3's board config has a `sleep()` that wakes on the crown, a
touch, a wrist tilt or double tap, the clock chip, or USB being plugged in or
pulled out. It runs on MicroPython and CircuitPython alike. On CircuitPython
it's built on `alarm`. On MicroPython it calls `machine` and `esp32` directly,
so only on CircuitPython does `alarm.wake_alarm` tell you why the watch woke
after a deep sleep:

```python
import board_config

board_config.display_drv.brightness = 0
woke = board_config.sleep(60_000, wake=("crown",))
board_config.display_drv.brightness = 1
print("woke on", woke)
```

`sleep(ms, wake=(...))` returns `"timer"` when the time ran out, or the name of
the source that fired, here `"crown"`. The sources a board takes are in
`board_peripherals.WAKE_SOURCES`. Pass `deep=True` for a deep sleep, which never
returns and restarts the watch:

```python
board_config.sleep(3_600_000, deep=True, wake=("crown",))
```

The touch screen works because its controller has an interrupt pin, which is an
ordinary `PinAlarm`. The watch's `sleep()` makes one `PinAlarm` for each line
its sources use, and a `TimeAlarm` for `ms`, and you can do the same on any
board. The
[source](https://github.com/PyDevices/omnipython/blob/main/board_configs/busdisplay/spi/t-watch-s3/board_peripherals.py)
shows how the crown, motion and clock sources are set up first.

## Limits

- On MicroPython, this has run only on an ESP32-S3, the T-Watch S3. How the
  original ESP32 holds a pin's pull in deep sleep, and boards that use the
  chip's USB-Serial-JTAG port as their console, are written from the chip's
  source and haven't been run.
- On a port that isn't an ESP32, only a `TimeAlarm` works. A `PinAlarm` raises
  `NotImplementedError`.
- `TouchAlarm` raises `NotImplementedError` on MicroPython. Wake on a touch
  screen's interrupt pin with a `PinAlarm` instead.
- A light sleep stops the ESP32-S3's native USB port, so the computer loses the
  serial console. `alarm` starts USB again afterwards, but a program that held
  the connection has to open the port again.
- Light sleep wakes on one level at a time: every `PinAlarm` in one call needs
  the same `value`.
- Each sleep clears the pin wakes (`esp32.wake_on_gpio`, `wake_on_ext0`,
  `wake_on_ext1`) that your program set earlier. A wake you turned on with
  `esp32.wake_on_touch` or `wake_on_ulp` stays on, and the chip can't wake on a
  gpio or ext0 pin beside it. A light sleep on a pin, and a deep sleep that
  wakes through ext0, then raise a `ValueError` that tells you to turn them off
  first. A sleep on a time alone, and a deep sleep whose pins all wake through
  ext1, go ahead.
- `preserve_dios` must be empty on MicroPython.

[CircuitPython's APIs on MicroPython and CPython](../reference/circuitpython-apis.md#alarm)
lists each difference. For a program that sleeps both ways and prints what woke
it, see [`alarm_simpletest.py`](../../examples/alarm_simpletest.py).
