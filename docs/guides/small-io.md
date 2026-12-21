# Small I/O

Read encoders, count edges, measure touch and frequency, communicate over
1-Wire, feed a watchdog, and save small values using these APIs. Pin numbers
below are examples; choose pins supported by your board.

## Encoder and counter

On MicroPython use firmware that provides `machine.Encoder` and
`machine.Counter`. On CircuitPython install the `machine` compatibility driver;
it needs `rotaryio` and `countio` respectively.

```python
from machine import Counter, Encoder, Pin

encoder = Encoder(0, Pin(10), Pin(11))
counter = Counter(0, Pin(12))
print(encoder.value(), counter.value())
encoder.deinit()
counter.deinit()
```

`value(new)` returns the previous value. The CircuitPython wrappers accept
`filter_ns` but do not apply a hardware filter.

## Touch and watchdog

`TouchPad` needs a touch-capable pin and, on CircuitPython, `touchio`.
`WDT` uses the board watchdog and resets the board if it is not fed in time.
Watchdogs often cannot be stopped once started.

```python
from machine import Pin, TouchPad, WDT

touch = TouchPad(Pin(10))
print(touch.read())
if hasattr(touch, "deinit"):
    touch.deinit()
watchdog = WDT(timeout=5000)
watchdog.feed()
```

## 1-Wire

Install the `machine` compatibility driver on CircuitPython (it includes
`onewire.py`, backed by `onewireio`). Connect a pull-up resistor and scan for
devices:

```python
from machine import Pin
from onewire import OneWire

bus = OneWire(Pin(10))
print(bus.scan())
```

## Frequency

On MicroPython install `frequencyio`; on CircuitPython use its native module.
The MicroPython implementation samples for `capture_period` milliseconds with
`machine.Counter`, or measures one high and low pulse on ports without it.
The property read blocks while it measures. On `mimxrt`, `machine.Counter`
reconfigures a unit on construction and cannot be probed beforehand, so avoid
mixing `FrequencyIn` with manual `machine.Counter` or `machine.Encoder` units
at the same low unit numbers.

```python
import frequencyio
from machine import Pin

pin = Pin(10)
with frequencyio.FrequencyIn(getattr(pin, "id", pin), capture_period=10) as signal:
    print(signal.value)
```

## Persistent values

Install `nvs` to store integers and blobs. On ESP32 MicroPython it delegates
to `esp32.NVS`; on CircuitPython it uses the second part of
`microcontroller.nvm` when available, otherwise a filesystem file. The filesystem
must be writable by the interpreter. The first part of NVM is reserved for
Wi-Fi settings; a Wi-Fi record that already extends into the NVS area must be
shortened before NVS can write. Custom NVM offsets must also avoid that area.
Call `commit()` to persist changes.

```python
import nvs

store = nvs.NVS("settings")
store.set_i32("count", 42)
store.commit()
print(store.get_i32("count"))
```
