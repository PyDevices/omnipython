# Using LVGL with OmniPython

How to run [LVGL](https://lvgl.io/) on the OmniPython display, input, and timing
packages, and what [`appdev/lvgl.py`](https://github.com/PyDevices/omnipython/blob/main/lib/appdev/lvgl.py) does for you.

## One binding for three interpreters

[omnipython-lvgl](https://github.com/PyDevices/omnipython-lvgl) bundles this
integration for each interpreter, from one generated binding:

| Port | Interpreter |
|---|---|
| [`ports/micropython`](https://github.com/PyDevices/omnipython-lvgl/tree/main/ports/micropython) | MicroPython firmware |
| [`ports/circuitpython`](https://github.com/PyDevices/omnipython-lvgl/tree/main/ports/circuitpython) | CircuitPython firmware |
| [`ports/cpython`](https://github.com/PyDevices/omnipython-lvgl/tree/main/ports/cpython) | CPython (`omnipython-lvgl` wheels on PyPI) |

All three share `displaydev`, neutral board capabilities, and `multimer`, so
the same LVGL Python code is portable across them. You can even develop it interactively in
[Jupyter](run-in-jupyter.md).

The rest of this page covers wiring LVGL up by hand, which is what you need with
upstream [lv_micropython](https://github.com/lvgl/lv_micropython) rather than
omnipython-lvgl.

## 1. Install the minimum OmniPython packages

```python
import omip
omip.install("omnipython")  # displaydev, appdev (with appdev.lvgl) and the rest of lib/
omip.install("github:PyDevices/omnipython/board_configs/<your_board>")
```

Replace `<your_board>` with a path from
[board configs](../boards/board-configs.md),
or follow
[install workflows](../get-started/install.md).

## 2. Build or obtain LVGL firmware

Follow upstream [lv_micropython](https://github.com/lvgl/lv_micropython) for your
board. OmniPython supplies the flush and input glue via `board_config.py`; LVGL
supplies the UI toolkit.

For production ESP32 projects, consider
[kdschlosser's lvgl_micropython](https://github.com/kdschlosser/lvgl_micropython)
C drivers wired through `BusDisplay`.

## 3. Wire `board_config` to LVGL

Your `board_config.py` should expose:

- `display_drv` — a `displaydev` driver with `blit_rect`, dimensions, and rotation
- neutral input callables where present: `host_read`, `touch_read`,
  `keypad_read`, `encoder_read`, `encoder_button_read`

Board configs describe hardware; they do not create an application-level `appdev.App`.
Connect LVGL's display flush callback to copy LVGL's draw buffer through
`display_drv.blit_rect` — or use the packaged `appdev.lvgl`, which does it
for you.

## `appdev.lvgl`

[`appdev/lvgl.py`](https://github.com/PyDevices/omnipython/blob/main/lib/appdev/lvgl.py) is the LVGL coordinator. It
lives in this repository's `lib/` and ships with `omnipython` (the mip package,
the wheel, and the frozen module in a omnipython-builds build), beside the
`board_config` idiom, `appdev`, `omnipython.events`, `omnipython.keys` and `multimer` it needs. The
sister projects carry only `lvgl` and `fs_driver`
([loading fonts at runtime](https://github.com/PyDevices/omnipython-lvgl/blob/main/docs/reference/fonts.md)).

With `appdev.lvgl`, LVGL input is wired automatically through its own
`app` (an `appdev.App`) and virtual touch / encoder / keypad devices.

> **Do not instantiate or poll `appdev` in an LVGL app.** `lv.task_handler()`,
> driven by `appdev.lvgl.event_loop` plus `multimer`, already drains input.
> Window-close (`QUIT`) is handled by the bridge's `HostInput` path.

Build the UI, then hand control over with `app.run()`.

### Wheel and swipe input

A mouse wheel or two-finger trackpad swipe drives the virtual encoder
device, so it adjusts whichever control the LVGL group has focused —
provided that control entered edit mode, which only happens once a click
lands on it (an LVGL core behavior: changing focus always drops edit mode,
so a handler that sets it back on must run on the `FOCUSED` event, not
`PRESSED`, which fires too early).

By default the encoder reads a single axis and never touches focus, matching
prior versions. Call `appdev.lvgl.set_wheel_mapping()` to change that:

```python
from appdev import lvgl
lvgl.start()

# Horizontal sliders read best adjusted along their own axis, with the
# perpendicular swipe stepping between them:
lvgl.set_wheel_mapping(adjust_axis="h", adjust_sign=-1, navigate=True)
```

- `adjust_axis`: `"v"` (default) or `"h"` — which axis adjusts the focused
  control's value. Match it to the control's orientation: horizontal
  sliders read best with `"h"`; vertical sliders and knobs, `"v"`.
- `adjust_sign`: `1` (default) or `-1` to flip the adjust direction.
- `navigate`: `False` (default) or `True` to let the other axis move group
  focus between controls (`lv.group_t.focus_next`/`focus_prev` on the
  default group) — wheel-only browse-and-tweak, with no keyboard or extra
  indev required.
- `navigate_sign`: `1` (default) or `-1` to flip which way focus travels.
  Separate from `adjust_sign` because the two axes come from different
  sources with their own conventions — SDL and Win32 disagree about the
  sign of vertical scroll, so "swipe down goes to the next control" is a
  claim about that axis on that platform, not about the mapping as a whole.

A wheel event's legacy integer delta and its float "precise" delta
disagree about which one is real depending on the platform's `_sdl2`
build — confirmed empirically to differ between a desktop MicroPython
build and a CPython one on the same machine. `appdev.lvgl` resolves
this per event already; if you ever read wheel deltas directly instead of
through `appdev.lvgl`, don't assume either field is the trustworthy one
without checking on your own target.

## One timer on every host

`appdev.lvgl` includes the LVGL `event_loop`, which runs on `multimer`: one
`multimer.Timer` runs `lv.timer_handler()` and re-arms itself to what LVGL
returns, so an idle screen wakes when LVGL wants it. There is no separate
async mode to choose. The same code runs on MCUs, desktop, PyScript and
Jupyter, and `multimer` picks how callbacks are delivered
([timers](timers.md)). `event_loop` still accepts an `asynchronous` argument,
but only for API parity; it is ignored.

The frame rate is the display's: `OMNIPYTHON_REFRESH_MS` changes it for LVGL and
non-LVGL apps alike, and `OMNIPYTHON_FPS_PRINT` prints it
([displaydev](displays.md)).

## Verifying an integration

Run [`appdev_lvgl_simpletest.py`](https://github.com/PyDevices/omnipython/blob/main/examples/appdev_lvgl_simpletest.py)
to check the display and event loop. You should see a greeting for two seconds.

[`lv_test_timer.py`](https://github.com/PyDevices/gallery/blob/main/lib/examples/lv_test_timer.py)
is a single smoke test. Its UI reports the
autodetected interpreter, OS, display driver class, screen, timer backend, and
LVGL version, plus a seconds counter, spinning arc, frame rate, and tap button.

`python examples/lv_test_timer.py kit` runs a timed LVGL timer and input check,
prints a `KIT_RESULT=` JSON line, then quits. To check it on every desktop
interpreter, run the same command under each one.

## See also

- [Architecture](../how-it-works/architecture.md)
- [displaydev](displays.md)
- [multimer](timers.md)
- [appdev](the-app-loop.md)
- [omnipython-lvgl](https://github.com/PyDevices/omnipython-lvgl) — the generator and the three ports,
  and [loading fonts at runtime](https://github.com/PyDevices/omnipython-lvgl/blob/main/docs/reference/fonts.md)
