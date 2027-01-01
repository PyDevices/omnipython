# appdev

Cross-platform input events with PyGame/SDL2-style types. `appdev` is the
poller and device mux (`App`, `HostEvents`, …). Event type constants
and namedtuples live in `inputevents`; SDL key codes live in `keycodes`.

For board wiring and application-owned coordinator setup, see **[App and board config](write-an-application.md)**.

## Quick start — poll loop

```python
import inputevents
import appdev

app = appdev.App()
keypad = appdev.Keypad(read=lambda: pressed_keys)  # set of key codes
app.register(keypad)

while True:
    for event in app.poll():  # always a list — safe to iterate
        if event.type == inputevents.KEYDOWN:
            print("down", event.key)
        elif event.type == inputevents.QUIT:
            break
```

## Quick start — subscribe

```python
import inputevents
import appdev

app = appdev.App()

def on_key(event):
    print(event)

app.on(inputevents.KEYDOWN, on_key)
app.on([inputevents.KEYDOWN, inputevents.KEYUP], on_key)
```

## Quick start — async

Pair appdev with [multimer](timers.md) on asyncio-native hosts:

```python
import appdev
from multimer import asyncio

app = appdev.App()

async def main():
    while True:
        for event in app.poll():
            handle(event)
        await asyncio.sleep(0)

app.run_async(main)  # Jupyter / PyScript; or asyncio.run(main()) on desktop
```

Or subscribe and let the auto-service drive the app:

```python
app.on(app.events.MOUSEBUTTONDOWN, handle)
```

## Application lifecycle

An app keeps itself alive past the end of the script body, so a trailing
`app.run()` is **optional**:

```python
app = appdev.App(board_config)

@app.every(20)
def on_frame(timer=None):
    ...

# no app.run() -- the app keeps running until it quits
```

`App` picks one of three strategies at construction, readable as `app.strategy`:

| `app.strategy` | Where | What happens |
|---|---|---|
| `"ambient"` | browser/PyScript, Jupyter, `python -i`, MCU REPL | The host already runs a loop that outlives the script. Timers arm immediately. |
| `"exit_hook"` | script mode on CPython / MicroPython / CircuitPython | An interpreter exit hook takes the main thread when the script ends and pumps until the app quits. |
| `"none"` | `-m` / `-c` entry points, or no hook available | Nothing will drive the app. `app.run()` is required. |

Call `app.run()` when you want the script to **block** at that point, or when
you need a nonzero process exit code — an exit-hook-driven app always exits 0,
because `SystemExit` cannot be raised usefully from an interpreter exit hook.

## Poll vs subscribe

| Pattern | When to use |
|---------|-------------|
| **Poll** | Main loop owns flow; inspect every event each frame. |
| **`app.on()`** | React to specific event types without a big `if` chain. |
| **`app.on([...])`** | Handle a whole family of events — all joystick or keypad types — in one callback. |

`app.poll()` **always** returns a list (possibly empty). It never returns `None`.

Once your own code calls `app.poll()`, even from inside an `app.every`
callback, the app stops delivering events on its service tick: only your
`poll()` calls deliver them from then on, so keep calling it.

## Touch and mouse

`Button`, `Motion` and `Wheel` events carry a `touch` field, so `event.touch`
always exists. It is true when the pointer is a finger. On the desktop SDL and
PyGame backends it is set by the host. In a browser, a finger down or up gives
a `FINGERDOWN` or `FINGERUP` event and a `Button` with `touch=True`, and moving
a finger gives a `FINGERMOTION` followed by a `Motion` with `touch=True`, as on
SDL. Drag code that reads only `Motion` works on a phone. `WinDisplay` always reports `touch=False` and sends no finger events.
The [PyScript display](displays.md#psdisplay) section covers the `touch` flag there.

## Built-in devices

| Device | Input contract |
|--------|----------------|
| `HostEvents` | `read()` returns ready-made events (desktop SDL/PyGame bridge). |
| `Touch` | `read()` returns a sequence of contacts (see the [touch read contract](write-an-application.md#touch-read-contract)); maps to mouse events. Device type `appdev.POINTER` (LVGL `INDEV_TYPE.POINTER`). |
| `Keypad` | `read()` returns a `set` of pressed key codes. |
| `Encoder` | `read()` returns scroll delta / button state. |
| `Joystick` | `joystick_driver` with PyGame-style `get_axis`, `get_button`, `get_hat`, … |
| `Mouse` | `read()` returns `(buttons, dx, dy, wheel)` reports, or `feed()` takes one; keeps a position on the display and maps to mouse events with `touch=False`. Device type `appdev.MOUSE` (LVGL `INDEV_TYPE.POINTER`, with a cursor). |
| `Keyboard` | `read()` returns `inputevents.Key` records, or `feed_hid()` takes a HID usage; keeps Caps Lock. Device type `appdev.KEYPAD`. |

Register devices with `app.register(dev)` or the constructor helpers
(`appdev.App(..., touch_read=...)`, `app.add_keypad(read=...)`, etc.).
`app.on_device(callback)` calls `callback(dev, added)` as one comes or goes.

(mice-and-keyboards-on-a-board)=

### Mice, keyboards and gamepads on a board

On a board, an `App` made from a board config follows the mice and keyboards
plugged into its USB host port, and the Bluetooth ones chosen
([Bluetooth input](bluetooth-input.md)). While one is in use the App has a
`Mouse` or a `Keyboard`, so your program gets mouse and key events the way it
gets touch, and `appdev.lvgl` gives LVGL a pointer with a cursor and a
keypad. Pull the last one out and the device goes again. You write nothing for
this: `appdev.hid` does it, and `app.hid.mouse` and `app.hid.keyboard` are the
devices it adds.

Gamepads send `JOYDEVICEADDED`, `JOYDEVICEREMOVED`, `JOYAXISMOTION`,
`JOYHATMOTION` and `JOYBUTTONDOWN`/`JOYBUTTONUP`. Use `instance_id` to track
each pad until it disconnects. Buttons, axes and hats are numbered from zero,
and a hat's y value is positive for up. The left stick or first hat moves the
pointer, and any of the first four buttons left-clicks. Set
`app.gamepad_pointer = False` to use the joystick events alone.

Choose devices to follow in each of the three input kinds. With automatic
following on and no choice for a kind, the App uses every USB input of that
kind. Set `PLUG_AND_PLAY = 0` in `settings.toml` to turn off the follower.

The host port is followed on an ESP32-P4, an ESP32-S31 and the Arduino GIGA,
whose host has a port of its own, and on any board where something already
started it. A board config can override automatic startup with
[`usb_host_port`](../boards/board-contract.md#specials-always-these-names).
On an ESP32-S2 or S3 with a native USB REPL, leave automatic startup off.
If a USB host is using the same controller, as it can through
the native USB connector of some ESP32-P4 boards, the app keeps that connection
up and retries on its next look. See [starting the USB
host](usb.md#the-board-as-a-usb-host). A computer's
mouse and keyboard come through its window instead.

### Joystick

```python
import appdev
import inputevents

class MyDriver:
    def get_instance_id(self):
        return 0
    # implement get_numaxes, get_axis, get_numbuttons, get_button, …

joy = appdev.Joystick(
    joystick_driver=MyDriver(),
    emulate_digital=[(0, 1)],  # optional: analog axes → hat motion
)
app.register(joy)
app.on(
    [
        inputevents.JOYAXISMOTION,
        inputevents.JOYHATMOTION,
        inputevents.JOYBUTTONDOWN,
        inputevents.JOYBUTTONUP,
    ],
    lambda e: print(e),
)
```

## Quit handling

When it has a display, the app handles quit implicitly: on
`inputevents.QUIT` it runs `before_quit` (if set), then each `on_quit` callback,
then stops its timers and calls `display.quit()`. Set `app.before_quit` for application-specific
teardown before the display is released. LVGL uses its own coordinator.

```python
app.before_quit = _lvgl_shutdown
```

A library that needs its own cleanup at quit uses `app.on_quit(fn)` instead,
which runs after `before_quit` and never replaces it or another callback.

Use **`app.quit_requested`** in output-only loops that do not dispatch
events (the auto-service still handles host QUIT when you call `poll` or run
`run`):

```python
import board_config
from board_config import display_drv
import appdev

app = appdev.App(board_config)

while not app.quit_requested:
    draw_frame()
    # Prefer app.run() for interactive apps; poll only when you
    # own a custom frame loop and need to drain events yourself.
```

Canonical interactive apps subscribe callbacks and stay alive with:

```python
app.on(app.events.MOUSEBUTTONDOWN, handle)
app.run()
```

`display_drv.quit()` only releases resources (REPL-safe); your loop must still
exit when `app.quit_requested` becomes true or you handle `inputevents.QUIT`.

## Custom events and devices

```python
import inputevents
import appdev

inputevents.register_event(types={"MINE": None}, classes={"Mine": "type a b"})
```

Query `appdev.App.current()` to discover
the active app instance.

## FAQ

**No events arrive** — call `app.poll()` frequently in your main loop.

**Touch coordinates wrong** — pass `touch_rotation_table` (or `rotation_table=` to `add_touch`) for your panel rotation.

**Joystick hats from analog sticks** — pass `emulate_digital=[(axis_x, axis_y), …]`.

## Application integration

Applications construct `appdev.App(board_config)`.
Board configs expose neutral hardware capabilities and never instantiate
an app. Display-only apps may omit appdev; LVGL uses `appdev.lvgl`.
See [App and board config](write-an-application.md), [Architecture](../how-it-works/architecture.md), and [Displays](displays.md).

## Examples

- [`appdev_simpletest.py`](../../examples/appdev_simpletest.py) moves a box with a timer and a touch.
- [`appdev_touch_calibrate.py`](../../examples/appdev_touch_calibrate.py) finds a touch screen's `touch_rotation_table`.

## Next

- [multimer](timers.md) — timers and async main loops
- [Displays](displays.md) — how backends feed the app
- [Example applications](https://github.com/PyDevices/gallery/tree/main/lib/examples)

## API reference

[appdev source and product docs](https://github.com/PyDevices/omnipython/tree/main/lib/appdev).
