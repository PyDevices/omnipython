# CircuitPython's APIs on MicroPython and CPython

Code written for CircuitPython's own modules can often run unchanged on
MicroPython-compatible firmware or on a desktop, because OmniPython provides
those modules under their CircuitPython names. This page says which ones, where
each runs, and where it differs from CircuitPython.

Where a module is in both CircuitPython and OmniPython, OmniPython follows
CircuitPython's names, arguments and behaviour. Where it can't, the difference is
listed under the module. On CircuitPython itself you use CircuitPython's own
native modules, so nothing here runs there unless it says so.

## At a glance

| Module | MicroPython firmware | Desktop CPython | Comes from |
|---|---|---|---|
| `audiocore`, `audiomixer`, `synthio`, `audiofilters`, `audiodelays`, `audiofreeverb`, `audiospeed`, `audiomp3` | yes | yes | [audiodsp](#audio) |
| `audiobusio.I2SOut`, `audioi2sin.I2SIn` | yes, with `audioif` built in | no | [audioif](#audio-hardware) |
| `frequencyio` | yes, with a counter or pulse timing | no | [frequencyio](#frequencyio) |
| `gifio` | yes, with `gifio` built in | yes, over Pillow | [gifio](#gifio) |
| `jpegio` | yes, with `jpegio` built in | yes, over Pillow | [jpegio](#jpegio) |
| `mdns` | yes, on ESP32, RP2 with Wi-Fi, unix and Windows | yes, over python-zeroconf | [mdns](#mdns) |
| `wifi` | yes | no | [wifi](#wifi) |
| `alarm` | yes, tested on the ESP32-S3 | no | [alarm](#alarm) |
| `usb_hid` | yes, on boards that can be a USB device | no | [usb_hid](#usb-hid) |
| `canio` | yes, on firmware with `machine.CAN` | no | [canio](#canio) |
| `mipidsi`, `dotclockframebuffer`, `rgbmatrix` | yes, on the chips named [below](#display-hardware) | no | [displayif](#display-hardware) |
| `picotts` | yes, opt-in, needs PSRAM | no | [picotts](#picotts) |
| `espcamera` | yes, on the ESP32-P4 | no | [cameraio](#espcamera) |
| `ulab` | yes, with `ulab` built in | no | [ulab](#ulab) |

"With X built in" means the firmware has to be built with that module. The
default `all` set includes each firmware module here except `picotts`, which is
opt-in, as
[Modules](https://docs.omnipython.org/en/latest/firmware/reference/modules.html)
lists. `wifi`, `alarm`, `usb_hid` and `canio` are Python packages or files, installed with `mip`.

Not on this page: CircuitPython's `displayio`, `digitalio`, `busio` and `board`.
MicroPython has its own `machine` for pins and buses, and OmniPython's
[board config](../boards/board-contract.md) names a board's peripherals. A
CircuitPython program that uses those modules directly doesn't run on
MicroPython as it stands.

## Audio

[audiodsp](https://github.com/PyDevices/audiodsp/blob/main/docs/reference/modules.md)
gives MicroPython and CPython CircuitPython's audio modules with the same import
names: `audiocore` (`WaveFile` and `RawSample`), `audiomixer`, `synthio`
(including `MidiTrack`), `audiofilters`, `audiodelays`, `audiofreeverb`,
`audiospeed` and `audiomp3`. They follow CircuitPython's `play()`, `stop()`,
`pause()` and `resume()` behaviour too. On a desktop, `pip install
omnipython-audiodsp` brings them; in firmware, the `audiodsp` module does.

Where one of them behaves differently from the CircuitPython you have, the
[upstream differences](https://github.com/PyDevices/audiodsp/blob/main/docs/how-it-works/upstream-diff.md)
page says where.

### Audio hardware

The audio modules make sound but don't send it anywhere. On MicroPython
firmware built with `audioif`, `audiobusio.I2SOut` and `audioi2sin.I2SIn` do:

```python
import audiobusio, audiocore, board

out = audiobusio.I2SOut(board.GPIO12, board.GPIO13, board.GPIO14)
out.play(sample, loop=True)
```

CircuitPython's own `I2SOut` example runs unchanged apart from the three pins.
It differs in a few ways: a second `I2SOut` raises `"Peripheral in use"` as in
CircuitPython, `pause()` leaves the bus clocking zeros instead of disabling the
channel, and `left_justified` and `external_clock` raise `NotImplementedError`.
For the extras (`port=`, `sample_rate=`, `main_clock_fs=`, `data_in=` and
`sink=`, which writes to a file on a desktop build), use `audioutility.I2SOut`,
which shares the same bus.
[audioif](https://github.com/PyDevices/omnipython-builds/blob/main/modules/audioif/README.md)
has the details, and [Portable audio](../guides/audio.md) shows the same sound
reaching hardware on every platform. `audiobusio` isn't available on desktop CPython: use `audiodev`
there.

## gifio

`gifio.OnDiskGif` and `gifio.GifWriter` have CircuitPython's API on MicroPython
firmware built with `gifio`, and on a desktop in `omnipython-desktop`, where they
run over Pillow. Two things differ, because there's no `displayio` here.
`OnDiskGif.bitmap` is a buffer of RGB565 pixels in native byte order, not a
`displayio.Bitmap`, with each frame drawn over the last as the GIF asks, and
`palette` is always `None`. `GifWriter` takes its `colorspace` from the module's
own constants, `gifio.RGB565`, `gifio.RGB565_SWAPPED`, `gifio.BGR565`,
`gifio.BGR565_SWAPPED` or `gifio.L8`, in place of a `displayio.Colorspace`. The
[stub](https://github.com/PyDevices/omnipython-builds/blob/main/modules/gifio/gifio.pyi)
lists each argument.

## jpegio

`jpegio.JpegDecoder` has CircuitPython's API on MicroPython firmware built with
`jpegio`, and on a desktop in `omnipython-desktop`, where it runs over Pillow.
The firmware module also has a `JpegEncoder`, which CircuitPython doesn't. Output
is RGB565. The
[stub](https://github.com/PyDevices/omnipython-builds/blob/main/modules/jpegio/jpegio.pyi)
lists each argument.

## mdns

`mdns.Server` announces what a device offers on the network and finds what
others offer, with CircuitPython's API. On firmware it runs on ESP32, on RP2
boards with a CYW43 radio, on unix and on Windows. A browser build has none. On a
desktop, `omnipython-desktop`'s `mdns.py` gives the same API over python-zeroconf.
See [mdns](../guides/mdns.md).

## wifi

`wifi.radio` over `network.WLAN`, so board code that joins a network runs
unchanged:

```python
import wifi
wifi.radio.connect("ssid", "password")
print(wifi.radio.ipv4_address, wifi.radio.ap_info.rssi)
```

It differs from CircuitPython in these ways:

- Addresses are strings, not `ipaddress.IPv4Address`.
- `wifi.ConnectionError` is a subclass of `OSError`, so catch `OSError` to run on both.
- `connect(..., timeout=0)` starts joining and returns at once. `channel=` is accepted and ignored.
- `Network.authmode` is the port's integer.
- There is no `socketpool`: use `socket` or `requests`.

To join the network in `settings.toml` or a network the board remembered, use
[`wifi_manager`](../guides/wifi.md), which also runs on CircuitPython.

## alarm

`alarm` puts the board to sleep and wakes it, with CircuitPython's API, from a
single file, [`alarm.py`](https://github.com/PyDevices/omnipython/blob/main/lib/alarm.py).
On CircuitPython the native module is used instead. On an ESP32 it needs
MicroPython 1.29 or newer; older firmware raises an `ImportError` that says so.
This isn't the Alarms app, which rings at a time of day.

```python
import alarm
import time
from boarddev import pin

wake = alarm.time.TimeAlarm(epoch_time=time.time() + 10)
button = alarm.pin.PinAlarm(pin(0), value=False, pull=True)
alarm.light_sleep_until_alarms(wake, button)
```

`boarddev.pin()` names a pin once for both interpreters: it returns a
`machine.Pin` on MicroPython and a `microcontroller.Pin` on CircuitPython.
[Sleep and wake](../guides/sleep-and-wake.md) walks through it. It differs from
CircuitPython in these ways:

- Only a `TimeAlarm` and a `PinAlarm` exist. `TouchAlarm` raises
  `NotImplementedError`; a touch screen wakes the board through its controller's
  interrupt pin, which is a `PinAlarm`.
- `TimeAlarm(epoch_time=time.time() + seconds)` runs on both, because most
  MicroPython firmware has no `time.monotonic`.
- `PinAlarm` takes a `machine.Pin` or a GPIO number as well as a
  `microcontroller.Pin`, and `value` is keyword-only.
- `preserve_dios` must be empty.
- A light sleep wakes on one level at a time, so every `PinAlarm` in a call has
  the same `value`. Deep sleep on an ESP32 needs RTC pins, and mixes levels only
  as far as the chip allows.
- After a deep sleep, `wake_alarm` names the pin that woke the board, and knows
  its `value` only for a pin that woke through `ext0`. After a timer wake,
  `wake_alarm.monotonic_time` is `0.0`, as on CircuitPython.
- `sleep_memory` is 2047 bytes on an ESP32, the RTC memory less a byte `alarm`
  keeps for the pin that woke the board. It's the same storage as
  `machine.RTC().memory()`, so don't use both.
- A light sleep on an ESP32-S3 stops its native USB port. `alarm` starts it
  again, and a program that held the port has to open it again. Set
  `alarm.restore_usb = False` to leave USB alone.
- On a port that isn't an ESP32, only a `TimeAlarm` works, through
  `machine.lightsleep` and `machine.deepsleep`, and a `PinAlarm` raises
  `NotImplementedError`.

On MicroPython it has run only on an ESP32-S3. The original ESP32's pull
handling and boards that use USB-Serial-JTAG as their console are written from
the chip's source and haven't been run.

## usb_hid

CircuitPython's `usb_hid` on MicroPython boards that can be a USB device, from
OmniPython, over `usb-device-hid`. `usb_hid.enable()` takes
CircuitPython's `Device` objects, including the custom gamepad and absolute
pointer. See [USB, both ways round](../guides/usb.md).

## canio

CircuitPython's `canio` over `machine.CAN`, so code that opens a CAN bus and
sends and receives frames runs on both. It needs firmware that has `machine.CAN`:
OmniPython's ESP32 firmware has it from 0.10.0rc10, with `canio` built in.

```python
import canio

with canio.CAN(tx=20, rx=19, baudrate=500_000, loopback=True) as can:
    with can.listen(timeout=1) as listener:
        can.send(canio.Message(id=0x123, data=b"hello"))
        print(listener.receive().data)
```

To open the bus with the same call on both interpreters, use
`canbus.open(tx, rx, baudrate=...)` from the `canbus` driver. It takes GPIO
numbers and returns a `canio.CAN` on either one. See `examples/canio_simpletest.py`.

You can try it with no transceiver. With `loopback=True` on ESP32, give one free
GPIO as both `tx` and `rx`, on either interpreter: the controller has to see its
own signal, and two separate unconnected pins take it bus-off.

It differs from CircuitPython in these ways:

- `tx` and `rx` are GPIO numbers, not `microcontroller.Pin` objects. They work
  on ESP32. On a port whose board fixes the CAN pins, pass `None` for both: a
  pin number raises `ValueError`.
- `CAN(..., controller=1)` picks the `machine.CAN` controller.
- There is one `Listener` at a time, as on CircuitPython's ESP32 port. A second
  `listen()` raises `ValueError` until the first is deinitialised.
- A `Match` list of any length works. The controller filters what it can and
  the rest is matched in Python, and a remote frame matches by id like a data
  frame.
- `Listener.in_waiting()` is 0 or 1.
- `loopback=True, silent=True` raises `ValueError` where the controller has no
  such mode, as on ESP32.
- `send()` raises `ValueError` for an id that doesn't fit its kind, and
  `RuntimeError` when the controller is bus-off or the frame can't be queued.
- Receive overruns aren't reported.
- `transmit_error_count` and `receive_error_count` raise `NotImplementedError`
  on a controller that doesn't count.

## Display hardware

The display modules in
[displayif](https://github.com/PyDevices/omnipython-builds/tree/main/modules/displayif)
keep CircuitPython's names where there is a CircuitPython module of the same job:

| Module | Runs on |
|---|---|
| `mipidsi` | ESP32-P4, i.MX RT 1176, STM32H747 and H757 |
| `dotclockframebuffer` | ESP32 (RGB LCD), i.MX RT 1062 |
| `rgbmatrix` | ESP32-S3, i.MX RT 1062, SAMD51, RP2 |

On a port that isn't listed, importing `mipidsi` or `dotclockframebuffer` fails.
`rgbmatrix` still imports there, and raises `NotImplementedError` for any `tile`
but 1. Boards running CircuitPython have these modules natively.

The arguments aren't always CircuitPython's: each module's stub, such as
[`mipidsi.pyi`](https://github.com/PyDevices/omnipython-builds/blob/main/modules/displayif/mipidsi.pyi),
has the exact signature. [Displays](../guides/displays.md) shows how a program
reaches any of them through `displaydev`.

## picotts

Text to speech on the board, behind the API of Adafruit's `adafruit_picotts`.
You hand it an OmniPython audio output instead of CircuitPython's `audiobusio`
object, and import it as `picotts`. It needs PSRAM and a firmware built with the
opt-in `picotts` module. See the
[picotts README](https://github.com/PyDevices/omnipython-builds/blob/main/modules/picotts/README.md).

## espcamera

On an ESP32-P4, `cameraio` is also importable as `espcamera`, with that module's
properties (`brightness`, `contrast`, `saturation`) alongside `cameraio`'s own.
The
[cameraio README](https://github.com/PyDevices/omnipython-builds/blob/main/modules/cameraio/README.md#written-for-espcamera)
says where a program written for `espcamera` needs a change.

## ulab

OmniPython firmware can carry `ulab`, the same project CircuitPython builds in.

## frequencyio

`frequencyio.FrequencyIn` measures input frequency on MicroPython using a
hardware `machine.Counter` where available, or pulse timing otherwise. The
measurement is synchronous. See [Small I/O](../guides/small-io.md).

## Everything else

A CircuitPython module that isn't on this page isn't provided on MicroPython or
CPython. If you need one,
[open an issue](https://github.com/PyDevices/omnipython/issues).
