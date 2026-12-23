# Troubleshooting

Product-level problems when installing, importing, or running PyDevices.
Harness- and example-specific issues are covered in
[the gallery's README](https://github.com/PyDevices/gallery#readme).

## Library messages and exceptions

The libraries print their messages and failures on the console. A failure
they work around, such as an optional part that won't load, stays quiet. Set
`OMNIPYTHON_LOG` to `1` to see those too, or turn it on in your program with
`boarddev.env_set("OMNIPYTHON_LOG", "1")`.

To collect them yourself, install a hook before you start
the libraries you want to observe. The hook receives the module name, the
message, and the exception object (or `None`). For example, you can collect
them in a list for a test:

```python
import boarddev

messages = []

def collect(source, message, exc):
    messages.append((source, message, exc))

previous = boarddev.set_log(collect)
boarddev.log("my_app", "Ready.")
boarddev.set_log(previous)
```

Call `boarddev.set_log(None)` to restore console output. A message logged
while your hook runs, or one it fails on, is printed instead. A Bluetooth
passkey always goes to the console and never to the hook, because someone has
to read it there. Some libraries, the Wi-Fi ones among them, still print for
themselves. The libraries stay silent about a failure they expect, such as a
feature this firmware or host doesn't have, about cleanup that fails while
something closes, and about most failures in code that runs for every frame,
packet or poll.

## Import errors

### `ModuleNotFoundError: No module named 'displaydev'`

The packages are not on `sys.path`.

- **Source checkout:** set `PYTHONPATH` / `MICROPYPATH` to `.:lib:utils` before
  running — see [Install](../get-started/install.md).
- **Device:** install via MIP into `/lib`.

### `ModuleNotFoundError: No module named 'board_config'`

Direct imports need a `board_config.py` for your hardware. Home and apps using
`appdev.load_board_config()` can instead start a [browser display](show-a-display-in-a-browser.md) on a board without one. Install a
[board config package](../boards/board-configs.md) or copy one into `lib/`:

```python
import mip
mip.install("github:PyDevices/omnipython/board_configs/sdldisplay")  # desktop SDL2
```

### Browser display cannot start

Set a password and connect Wi-Fi before starting the app. If the frame does
not fit in memory, reduce `OMNIPYTHON_WIDTH` and `OMNIPYTHON_HEIGHT`, or use
a board with PSRAM. See the [browser display guide](show-a-display-in-a-browser.md).

## Install failures

### `mip` network or SSL errors on device

Use `mpremote mip install` from your PC, or copy files with `mpremote cp`. Check
Wi-Fi on the board for OTA installs.

### `ImportError: No module named 'framebuf'` on CircuitPython

CircuitPython has no MicroPython-compatible `framebuf`. Install the shim from
[pygraphics](https://github.com/PyDevices/pygraphics)
([`lib/pygraphics/framebuf.py`](https://github.com/PyDevices/pygraphics/blob/main/lib/pygraphics/framebuf.py); MIP package `pygraphics`, PyPI
`omnipython-pygraphics`).

## Display issues

### Blank window on desktop (CPython)

1. Check that SDL2 loads from the wheel or your system packages. See the
   [desktop prerequisites](../get-started/install.md#system-prerequisites-desktop).
2. Try **`PGDisplay`** (PyGame) instead of SDL2.
3. Run a minimal draw script; a window should appear immediately.

### Wrong colors or garbled pixels on an MCU

1. Verify the correct [board config](../boards/board-configs.md) for your wiring.
2. Check `requires_byteswap` / `BusDisplay.disable_auto_byteswap()`
   (defined in [`displaydev`](https://github.com/PyDevices/omnipython/blob/main/lib/displaydev/__init__.py)).
3. Confirm the SPI / I80 pins match your schematic.

### Touch coordinates wrong or inverted

The touch driver's rotation must match the display's. Set `display.rotation`;
it passes the value on to the app's touch device, so check that your
`touch_rotation_table` suits the panel. See
[touch-drivers.md](../boards/touch-drivers.md).

## WSLg: square artifact and drag lag on touchscreens

**Symptom:** on a touchscreen under Ubuntu/WSLg, a long press shows a small
square popup at the touch point, and dragging arrives in bursts rather than
smoothly. Mouse clicks and drags never show the square and are not laggy. This
reproduces identically under `micropython`, CircuitPython, and CPython, with
either `SDLDisplay` or `PGDisplay`.

**Cause:** not a OmniPython bug. WSLg forwards touch from the Windows host over
the RDP Input Extension Protocol
([MS-RDPEI](https://learn.microsoft.com/en-us/openspecs/windows_protocols/ms-rdpei/)),
which negotiates `CS_READY_FLAGS_SHOW_TOUCH_VISUALS` and applies Windows' legacy
"press and hold to right-click" gesture disambiguation. The square is that
gesture's touch-visual feedback; the hold-to-disambiguate delay is the drag lag.
This happens before the event reaches X11 or the app. Confirmed environmental by
reproducing the identical behavior in `mousepad` (an unrelated GTK app) in the
same WSLg session; disabling Windows' *Settings → Bluetooth & devices → Touch →
"Press and hold for right-click"* does **not** remove it, consistent with the
gesture being applied at the RDP/WSLg layer.

**Fix:** none from application code — OmniPython's SDL2 / PyGame event handling
already treats touch and mouse identically. Native Windows builds
(`micropython.exe`, `python.exe`) are unaffected because they receive touch
directly from the Windows touch stack; native (non-WSL) Linux is unaffected too.
Prefer mouse input, or native Windows/Linux, for latency-sensitive touch testing.

## Slow or uneven replies over Wi-Fi

If a board answers each request late (pictures, REPL lines or pings take
hundreds of milliseconds or several seconds), Wi-Fi power saving is the
usual cause. Turn it off with
`wifi.radio.power_management = wifi.PowerManagement.NONE`; see
[Slow replies: turn off power saving](wifi.md#slow-replies-turn-off-power-saving).
Check the signal strength too: below about -75 dBm, moving the board helps
more than any code change.

## Slow start or audio dropouts on MicroPython

If a program starts slowly or its sound drops out in a regular rhythm, look for
these two habits in code that runs often or reads big files. Both cost little on
CPython. On MicroPython they turn into a system call for each byte or each
folder, and that gets expensive when the code sits on a slow drive, such as a
network share or a WSL folder opened from Windows.

**Import `struct`, `time`, `os` and similar modules at the top of the file, not
inside a function.** MicroPython lets a file replace these built-ins, so every
`import struct` searches each folder on `sys.path` first, even after the first
one. With four folders on a WSL drive, each import took about 9 ms on
`micropython.exe`, and more while audio was playing. A status call that did this
four times, twice a second, stalled the audio timer long enough to hear.

```python
import struct


def dropped(status):
    return struct.unpack_from("<Q", status, 80)[0]
```

**Read a whole file at once when you can.** `for line in file` and `readline()`
read one byte per system call. On `micropython.exe`, a 52 KB file took:

| Where the file is | `for line in file` | `file.read()` |
|---|---|---|
| WSL drive | 15.6 s | 86 ms |
| Local disk | 223 ms | 3 ms |

If the file is too big for memory, use `file.readinto()` with a buffer and split
the lines yourself.

## Still stuck?

Open an issue on the repository that owns the component, or ask in
[OmniPython Discussions](https://github.com/PyDevices/omnipython/discussions).
Include board / OS, MicroPython or CPython version, the `board_config` path, and
a minimal reproduction script.
