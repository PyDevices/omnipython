# Displays

The `displaydev` product package in OmniPython provides several
display driver classes. All expose a drawing surface compatible with
MicroPython's `framebuf` API; gallery demonstrates them.

See [Architecture](../how-it-works/architecture.md) for how drivers connect to `board_config.py`.

## Pick a driver

| Your target | Driver class | Board config example |
|-------------|--------------|----------------------|
| MicroPython MCU (SPI/I80) | `BusDisplay` | `board_configs/busdisplay/spi/...` |
| CPython / MicroPython Unix desktop | `SDLDisplay` | [`board_configs/sdldisplay/`](https://github.com/PyDevices/omnipython/tree/main/board_configs/sdldisplay) |
| Windows CPython (native Win32) | `WinDisplay` | [`board_configs/windisplay/`](https://github.com/PyDevices/omnipython/tree/main/board_configs/windisplay) |
| Windows / Chromebook (PyGame easier) | `PGDisplay` | [`board_configs/pygamedisplay/`](https://github.com/PyDevices/omnipython/tree/main/board_configs/pygamedisplay) |
| RGB framebuffers, USB video and HUB75 | `FBDisplay` | [Board configs](../boards/board-configs.md#hub75-led-matrix-panels) |
| Jupyter notebook | `JNDisplay` | [`board_configs/jupyterdisplay/`](https://github.com/PyDevices/omnipython/tree/main/board_configs/jupyterdisplay) |
| PyScript browser | `PSDisplay` | [`board_configs/pyscriptdisplay/`](https://github.com/PyDevices/omnipython/tree/main/board_configs/pyscriptdisplay) |
| A board with no screen, shown in a browser | `RemoteDisplay` | [Show a display in a browser](show-a-display-in-a-browser.md) |

Install the matching [board config](../boards/board-configs.md) — it constructs the driver for you.

## Display classes

### BusDisplay

For microcontrollers on **MicroPython and CircuitPython**.

- MicroPython: uses `spibus` / `i80bus` or community C bus drivers ([lvgl_micropython](https://github.com/kdschlosser/lvgl_micropython)).
- CircuitPython: uses Adafruit FourWire / ParallelBus — see [board configs](../boards/board-configs.md).

### SDLDisplay

SDL2 desktop backend (CPython, MicroPython Unix, CircuitPython Unix). Uses an SDL texture as GRAM. It is the default on MicroPython Unix and available on CPython via [`board_configs/sdldisplay/`](https://github.com/PyDevices/omnipython/tree/main/board_configs/sdldisplay).

SDL2 bindings for **`SDLDisplay`**: `import _sdl2` from [`omnipython-desktop`](run-on-the-desktop.md) (PyPI) or the MIP desktop board package in [OmniPython](https://github.com/PyDevices/omnipython) ([`utils/_sdl2.py`](https://github.com/PyDevices/omnipython/blob/main/utils/_sdl2.py)). A native `_sdl2` module is used when already present in the firmware or environment. On Windows, `omnipython-desktop` brings `SDL2.dll` in the `pysdl2-dll` package and `_sdl2` loads that one; without it, Windows looks for `SDL2.dll` in its usual places. See [omnipython-desktop](run-on-the-desktop.md).

**The window shows the OmniPython mark** in its taskbar entry and window switcher on Linux and macOS. Give it your own icon with `SDLDisplay(..., icon=(pixels, width, height))` or `display.set_icon(pixels, width, height)`, where `pixels` is `width * height * 4` bytes of red, green, blue and alpha, row by row; `icon=None` keeps the desktop's own. On Windows, `micropython.exe` already carries the mark, so the window takes it from there; under `python.exe` the window draws the mark itself, rather than show Python's. The icon needs a `_sdl2` that has `SDL_SetWindowIcon`; with an older one the window opens without it.

### WinDisplay

Native Win32 HWND backend for **CPython on Windows** (`uwin32`). Logical RGB565 GRAM, handed to `StretchDIBits` as a 16-bit `BI_BITFIELDS` DIB, so the framebuffer is presented with no colour conversion and no copy. `show()` skips a frame with nothing pending, and blits only the changed rows when the scale is a whole number. `displaydev.auto.AutoDisplay` picks it on `win32`. It moves on to pygame, then SDL, only when this Python can't import it, and prints why; if WinDisplay can't open its window, you get that error rather than a window opened some other way. Explicit config: [`board_configs/windisplay/`](https://github.com/PyDevices/omnipython/tree/main/board_configs/windisplay).

**Sizes are real pixels, at any display scaling.** WinDisplay makes the process per-monitor DPI aware before it measures the screen or opens a window, so on a display scaled to 150 % a 640x480 panel at `scale=1` is 640x480 pixels on the glass, crisp, and the work area it fits the window into is the real one. If your program declares a DPI awareness of its own (in its manifest, or with `SetProcessDpiAwarenessContext` before the first display opens), yours stands.

**Open it maximised** and the panel fills the window: `WinDisplay(maximized=True, scale=2)` opens maximised into the work area (the screen less the taskbar), with the panel the window's client area divided by `scale`, rounded down to even, and drawn at that scale. On a 1920x1080 client, `scale=3` gives a 640x360 panel. `width`, `height`, `x` and `y` are ignored, and the scale is never shrunk to fit; `rotation` still says which way up the panel is. Read the size from `display.width` / `display.height` once it is open, or call `displaydev.windisplay.maximized_size(scale)` to learn it before opening anything. Pass `scale=None` and the window picks its own: the largest whole scale that keeps the panel at least 800x480, and 1 at the least, so a 1920x1080 screen gets 2 and a 1600x900 laptop gets 1; `displaydev.windisplay.maximized_scale()` tells you which before you open it. `SDLDisplay` and `PGDisplay` take `maximized=True` and `scale=None` the same way, on Windows and Linux. The desktop board config opens maximised by default on Windows, Linux and Android; see [Board configs](../boards/board-configs.md#default-config).

A maximised display keeps the size it opened at. Restore the window and the panel stays the same: WinDisplay's restored window is the panel at its scale, and SDL scales the panel into whatever window it has. Pass `rotation=` up front rather than rotating it later.

On Android, `maximized=True` makes the panel the area the app can draw, the screen less its status and navigation bars, divided by `scale` and rounded down (`scale=None` picks it as on the desktop, holding 480x800 when the phone is upright), so Home fills a phone with no bars at its sides. `width` and `height` then only say which way the phone turns: wider than tall locks it landscape. The desktop board config does this on Android by default, picking the scale unless you set `OMNIPYTHON_SCALE`; set `OMNIPYTHON_WIDTH` and `OMNIPYTHON_HEIGHT` for a fixed panel instead.

```python
import os
os.environ["OMNIPYTHON_SCALE"] = "2"
import board_config

d = board_config.display_drv
print(d.width, d.height)   # e.g. 800 414 on a 1600x900 screen
```

**Width and height must be even.** DIB scanlines are DWORD-aligned, which RGB565 rows only satisfy at an even width, and rotation swaps the two. Odd dimensions raise `ValueError` at construction.

### PGDisplay

PyGame desktop backend. `displaydev.auto.AutoDisplay` (used by [`board_configs/desktop/`](https://github.com/PyDevices/omnipython/tree/main/board_configs/desktop)) selects it after `WinDisplay` on Windows, and first on other CPython desktops; if PyGame is not installed it falls back to `SDLDisplay`. Explicit config: [`board_configs/pygamedisplay/`](https://github.com/PyDevices/omnipython/tree/main/board_configs/pygamedisplay).

### FBDisplay

Wraps hardware framebuffers, including CircuitPython `framebufferio.FramebufferDisplay`,
`dotclockframebuffer`, USB Video and `rgbmatrix`.

For RGB matrices, see [HUB75 panels](#hub75-panels).

USB Video lets a board stream the framebuffer as a USB webcam (RP2040; host support varies).

### RemoteDisplay

A display with no panel, shown and used in a browser on the board's network.
`displaydev.remotedisplay.mirror` shows an `FBDisplay` panel there as well, and
the board serves a Motion JPEG stream for VLC. See
[Show a display in a browser](show-a-display-in-a-browser.md).

### JNDisplay

Jupyter Notebook output via an interactive `ipywidgets` image. Input (mouse, wheel, keyboard) is captured by `JNDevices` (`ipyevents`) and delivered as events. Config: [`board_configs/jupyterdisplay/`](https://github.com/PyDevices/omnipython/tree/main/board_configs/jupyterdisplay).

### PSDisplay

PyScript browser canvas. Input (pointer/touch/pen, wheel, keyboard, gamepad) is captured by `PSDevices` and delivered as events. Config: [`board_configs/pyscriptdisplay/`](https://github.com/PyDevices/omnipython/tree/main/board_configs/pyscriptdisplay). See [PSDisplay](#psdisplay).


Display backends expose input without choosing an application coordinator.
Applications using the optional [`appdev`](the-app-loop.md) app can drain the
backend's [`inputevents`](the-app-loop.md) records through a **`HostEvents`**. The
input source depends on what each platform exposes:

| Backends | Input source | Wired via |
|----------|--------------|-----------|
| `SDLDisplay`, `PGDisplay`, `WinDisplay` | System-wide OS queue drain (module `get_events`, also on `display_drv.get_events`) | `appdev.App(..., host_read=display_drv.get_events)` |
| `JNDisplay`, `PSDisplay` | Per-surface `PSDevices` / `JNDevices`, exposed as `display_drv.get_events` | `appdev.App(..., host_read=display_drv.get_events)` |

With appdev, handlers see the same `inputevents` objects, so application code does
not need to know which backend is active. LVGL instead connects these neutral
backend capabilities through its own `appdev.lvgl` coordinator.

### Desktop (SDL2, PyGame)

SDL2 and PyGame provide a real OS event queue. The driver module drains it and
converts each event to an `inputevents` object:

```python
from displaydev.sdldisplay import SDLDisplay
import appdev

display_drv = SDLDisplay(...)
app = appdev.App(
    displays=[display_drv],
    host_read=display_drv.get_events,
)
```

Use `poll_event()` only for optional manual single-event checks — not as the
`host_read=` callback (it returns one event, not a list).

Desktop hosts (`SDLDisplay`, `PGDisplay`, `WinDisplay`) set
`display_drv.quit_chord` to **CTRL+Q** (`keycodes.K_q` + `keycodes.KMOD_CTRL`).
`HostEvents` matches that chord with `keycodes.chord_matches` and emits
`inputevents.QUIT`. Window-close still emits `inputevents.QUIT` from SDL/PyGame.
MCU drivers leave `quit_chord` as `None`.

Pointer coordinates use `display_drv.touch_scale` (see `capabilities()` per
backend); `HostEvents` divides mouse events by that scale.

This captures mouse motion/buttons, the wheel, the keyboard, the window-close
(`QUIT`) event, and **joysticks/gamepads** (`JOYAXISMOTION`, `JOYBALLMOTION`,
`JOYHATMOTION`, `JOYBUTTONDOWN`, `JOYBUTTONUP`). Connect controllers before
launching — hot-plugging after startup is not handled.

### Browser / notebook (PyScript, Jupyter)

`PSDevices` (PyScript) and `JNDevices` (Jupyter) capture all available input on
the canvas/widget and turn it into the same `inputevents` objects. The
display owns that drain as `get_events`:

```python
from displaydev.pyscriptdisplay import PSDisplay
import appdev

display_drv = PSDisplay("display_canvas", width, height)
app = appdev.App(
    displays=[display_drv],
    host_read=display_drv.get_events,
)
```

Each captures:

- **Pointer** — `MOUSEMOTION` on every move and `MOUSEBUTTONDOWN` /
  `MOUSEBUTTONUP` for any button. On PyScript this uses Pointer Events, so mouse,
  touch, and pen all work (with the `touch` flag set for non-mouse pointers).
- **Wheel** — `MOUSEWHEEL` (also consumed by encoder devices).
- **Keyboard** — `KEYDOWN` / `KEYUP` with SDL-style key codes, names, and
  modifier masks (incl. left/right modifier variants) via `keycodes` and
  displaydev DOM helpers.
- **Gamepad** (PyScript only) — `JOYAXISMOTION` / `JOYBUTTONDOWN` /
  `JOYBUTTONUP`, polled from the Gamepad API on each `read()`.
- **Quit** — `PSDisplay` / `JNDisplay` set `quit_chord` to browser/TV Back
  (`keycodes.K_AC_BACK`). `HostEvents` turns that KEYDOWN into `inputevents.QUIT`
  (same as closing an SDL window). Reassign if the host intercepts Back:

```python
import keycodes

display_drv.quit_chord = (keycodes.K_c, keycodes.KMOD_CTRL)  # e.g. CTRL+C on Jupyter
```

> **Caveat:** key events require the canvas/widget to be focused (click it
> first), and the notebook/browser front end may consume some keys (arrows,
> space, `Ctrl`/`Cmd` shortcuts) before they reach the helper. This makes
> keyboard input on these backends less reliable than on the desktop SDL/PyGame
> backends.
>
> Rotation on these backends only reshapes the surface (e.g. 320×480 ↔ 480×320);
> it does not physically rotate, so pointer coordinates need no rotation
> remapping.

## HUB75 panels

Pick the config for your controller and panel size from [HUB75 LED matrix
panels](../boards/board-configs.md#hub75-led-matrix-panels). CircuitPython uses
the board's built-in `rgbmatrix`. MicroPython requires OmniPython firmware
built with `displayif` and a Protomatter backend for your MCU. If `import
rgbmatrix` fails, check which firmware you installed before loading the config.

The config exposes a 16-bit RGB565 `board_config.display_drv`. Draw through
that object and call `show()` to refresh the matrix. Check the panel's input
connector, power and scan layout against the controller manufacturer's guide.
On MatrixPortal S3, set the address-E jumper for your 64×64 panel. FeatherWing
configs expect the default wiring for the named host. [MatrixPortal S3 pinout](https://learn.adafruit.com/adafruit-matrixportal-s3/pinouts)
and [RGB Matrix FeatherWing pinout](https://learn.adafruit.com/rgb-matrix-featherwing/pinouts).

## Canvases

Anything you can draw on implements the framebuf API:

- The display itself
- `framebuf` bytearrays
- `pygraphics.BMP565` bitmap files
- `displaybuf.DisplayBuffer` (see [gallery utils](https://github.com/PyDevices/gallery/tree/main/lib/utils))

## Timing

gallery does not include a task scheduler. Options:

- **`asyncio`** — works on CPython, MicroPython, and PyScript (required there)
- **[multimer](timers.md)** — one `Timer` on every host; it rides the page's loop on PyScript

## Frame rate

To see how fast an app draws, switch on the display's meter and read it:

```python
display_drv.measure_fps(True)        # or OMNIPYTHON_FPS=1 in the environment
...
display_drv.fps()
# {"fps": 29.8, "avg_fps": 29.5, "frames": 1180, "seconds": 40.0,
#  "present_ms": 4.2, "present_ms_max": 12.0, "busy": 0.13,
#  "flushes": 0, "pixels": 0}
display_drv.fps_reset()              # start a fresh measurement
display_drv.fps_print(5)             # one line every 5 s; 0 stops it
```

`OMNIPYTHON_FPS=1` measures any example without editing it, and
`OMNIPYTHON_FPS_PRINT=5` also prints a line every five seconds, for tailing a
log:

```text
fps 29.8 avg 29.5 frames 1180 present 4.2 ms (max 12.0) busy 13%
```

`fps` is the last whole second and `avg_fps` everything since it was switched
on or reset. `present_ms` is the time spent inside the present call per frame,
and `busy` is the share of wall time spent there: a slow frame rate with a high
`busy` means the display is the bottleneck, a low one means the app is.

A frame is one `show()`. On a panel LVGL draws into directly, LVGL presents
with `flush_rect()` once per dirty area, so `appdev.lvgl` calls
`frame_done()` when a frame's last area is out; those `flush_rect()` calls are
counted as `flushes` and `pixels`, not frames.

It is off by default and costs nothing then: `show` and `flush_rect` are the
class's own methods until you switch it on, and again after
`measure_fps(False)`.

### Refresh rate

To run any app at another frame rate without touching its code or its board
config, set `OMNIPYTHON_REFRESH_MS`:

```bash
OMNIPYTHON_REFRESH_MS=16 OMNIPYTHON_FPS_PRINT=5 micropython lv_test_timer.py   # about 60 fps
OMNIPYTHON_REFRESH_MS=50 OMNIPYTHON_FPS_PRINT=5 micropython lv_test_timer.py   # about 20 fps
```

It replaces the display's `refresh_period_ms` (33 ms, or 16 in the browser)
when the driver starts. Everything that paces frames reads that one attribute:
`appdev.App`'s refresh timer, the display's frame clock, and
`appdev.lvgl`'s LVGL refresh timer, so LVGL and non-LVGL apps both follow
it. A board config can set it with `boarddev.env_set("OMNIPYTHON_REFRESH_MS",
16)` before it builds the display, on hosts where there is no environment.

Unset, zero or not a number leaves the display's own period. An app that
passes `appdev.App(..., refresh_period=N)` has chosen its rate in code and keeps
it; `refresh_period=0` still means the app presents frames itself.

On a native double-buffered framebuffer (the ESP32-P4 DSI panels), `FBDisplay`
times four flips when it starts, about 67 ms at 60 Hz, and uses the panel's
real period, so a 60 Hz panel reports 17 ms rather than 33.

## Vertical scrolling

Many drivers expose **ILI9341-style** vertical scroll: a top fixed band (TFA), a scrollable middle (VSA), and a bottom fixed band (BFA). You define regions with `set_vscroll(tfa, bfa)` or `vscrdef`, then move content with the `vscroll` property (wrapper around `vscsad`).

The [**omnipython_demo**](https://gallery.omnipython.org/pyscript/pyodide.html?modules=omnipython_demo&deps=omnipython-pygraphics) example demonstrates this model, covers drawing at `vscroll = 0` during redraw, and shows auto-scroll with `multimer`.

Related examples: [`feathers.py`](https://gallery.omnipython.org/pyscript/pyodide.html?modules=feathers&deps=omnipython-palettes,omnipython-pygraphics) (hardware scrolling with a palette), [`appdev_encoder_test.py`](https://gallery.omnipython.org/pyscript/pyodide.html?modules=appdev_encoder_test) (encoder).

## Rotation

BusDisplay uses CircuitPython-style rotation degrees (`0`, `90`, `180`, `270`).

Rotating swaps `width` and `height`, so read them after you set the rotation.
On the desktop, `OMNIPYTHON_ROTATION` sets it from outside the program.

Known issues: Unix SDL rotation clears the screen; scrolling while rotated has edge cases on desktop and MCU — track work on [GitHub Issues](https://github.com/PyDevices/omnipython/issues).

## Write your own backend

`AutoDisplay` (what the desktop board config calls) looks its backend up in a small registry, [`backends`](https://github.com/PyDevices/omnipython/blob/main/lib/backends.py). You can register one of your own.

```python
# in your backend's package
import backends
backends.register("display", "hls", "castdisplay.hls_display:HlsDisplay", probe=have_ffmpeg)

# board_config.py
import backends
backends.require("display", "hls", module="castdisplay.hls_display")
display_drv = AutoDisplay(1280, 720, port=8091)   # extra keywords go to the winner
```

`register` takes a name, a `"module:Class"` string (nothing is imported until the backend is tried), and an optional `probe()` that returns false when this machine can't run it. `require` imports the module you name, which registers the backend, and raises an `ImportError` that names the module if it isn't installed.

`AutoDisplay` tries, in order:

1. the backend named by the `OMNIPYTHON_DISPLAY` environment variable, if it is set, and nothing else. The built-in names are `wasm`, `pyscript`, `jupyter`, `android`, `win`, `pygame` and `sdl`;
2. the backends your config `require`d, in the order it asked, skipping any whose probe says no;
3. the built-in backends for this host.

A backend that isn't built in is never picked unless a config required it or you named it, so a backend that streams to a TV never chooses itself. A backend from outside the box is called as `Class(width=..., height=..., **extra)`, with whatever extra keywords you gave `AutoDisplay`. Its constructor takes `width` and `height`, optionally `rotation`, and whatever keywords of its own it documents. `AutoDisplay` passes `rotation` only when the caller asks for one: `AutoDisplay(1280, 720, rotation=90)` calls `Class(width=1280, height=720, rotation=90)`, and `AutoDisplay(1280, 720)` passes no rotation. A backend without a `rotation` parameter works until someone asks for a rotation; then Python raises a `TypeError` that names the backend. `scale`, `title`, `quiet` and `maximized` are window hints for the built-in window backends and are never passed to yours, so a config that sets them still works. It can raise `backends.Decline` to hand the choice to the next one.

On MicroPython there is no scanning for installed backends: `require` is the only way in. A frozen module imports like any other, so what you freeze decides what is present and `require` decides what is used.

castdisplay's HLS and Miracast displays register themselves as `hls` and `cast`, so a config that `require`s one gets it from `AutoDisplay`; `OMNIPYTHON_DISPLAY=hls` names one for a single run. Their options go through `AutoDisplay` as keywords (`port=` for `hls`, `sink=` and `kind=` for `cast`); see the [castdisplay guide](https://github.com/PyDevices/apps/blob/main/docs/guides/cast-to-a-tv.md#let-autodisplay-pick-a-cast-display).

## Next

- [Display backend internals](../how-it-works/displaydev-internals.md) — GRAM/present model, 565 API, color conversion per backend
- [Events](the-app-loop.md)
- [Drawing and fonts](https://github.com/PyDevices/pygraphics/blob/main/docs/guides/draw-shapes.md)
- [Display drivers (chips)](../boards/display-drivers.md)

## API reference

[displaydev source and product docs](https://github.com/PyDevices/omnipython/tree/main/lib/displaydev).
