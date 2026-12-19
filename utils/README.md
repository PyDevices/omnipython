# Desktop utility modules

Every non-debris library module placed directly under this directory is
automatically included in both the pip and MIP `omnipython-desktop` packages and
in [`omnipython-desktop.toml`](../omnipython-desktop.toml). Utilities do not publish as separate packages.

| Module | Role |
|---|---|
| [`mdns.py`](mdns.py) | CircuitPython's `mdns` API over python-zeroconf, which omnipython-desktop installs ([`requirements.txt`](requirements.txt)) |
| [`micropython.py`](micropython.py) | CPython compatibility shim for common MicroPython decorators and helpers |
| [`frame_recorder.py`](frame_recorder.py) | FFmpeg recording for desktop displays |
| [`gifio.py`](gifio.py) | Play and record animated GIFs, MicroPython's `gifio` API over Pillow; says how to install Pillow when it's missing |
| [`jpegio.py`](jpegio.py) | JPEG encode and decode, MicroPython's `jpegio` API over Pillow; says how to install Pillow when it's missing |
| [`pngio.py`](pngio.py) | PNG encode and decode, MicroPython's `pngio` API over Pillow; says how to install Pillow when it's missing |
| [`svgio.py`](svgio.py) | SVG decode, MicroPython's `svgio` API. On a desktop [`_svgio_resvg.py`](_svgio_resvg.py) draws with resvg and Pillow, and says how to install them when they're missing; under Pyodide [`_svgio_canvas.py`](_svgio_canvas.py) draws with the browser's canvas and needs nothing installed. [`_svgio_compact.py`](_svgio_compact.py) reads the compact form and [`_svgio_colour.py`](_svgio_colour.py) reads colours for both |
| [`_usb_pyusb.py`](_usb_pyusb.py) | A PyUSB device with the calls a board's `usb.core` makes, so the `usb.host` DFU, HID, MTP, CDC and MSC packages run on a computer; they wrap the device themselves ([USB guide](../docs/guides/usb.md#a-computer-as-the-host)) |
| [`tflite.py`](tflite.py) | Run a `.tflite` model with the firmware's `tflite` API, over LiteRT, which isn't installed with the package (`pip install ai-edge-litert`); says how to install it when it's missing |
| [`ttfio.py`](ttfio.py) | TrueType glyphs as coverage masks, MicroPython's `ttfio` API over freetype-py, drawn unhinted as boards draw them; says how to install freetype-py when it's missing |
| [`_sdl2.py`](_sdl2.py) | Pure-Python SDL2 FFI fallback; on Windows it loads the `SDL2.dll` from `pysdl2-dll`. Beyond the window, it reads gamepads' state through SDL's joystick calls |
| [`uwin32.py`](uwin32.py) | Pure-Python Win32 FFI fallback |

Firmware-frozen modules resolve before `lib` in the documented preferred
`MICROPYPATH`, so bundled fallbacks do not replace native firmware modules.
