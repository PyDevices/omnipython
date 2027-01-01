# Install

This page covers installing OmniPython. For general `mip`, `micropython -m mip`,
and `mpremote mip` usage, see the [OmniPython package index](https://lib.omnipython.org).

## Stock MicroPython

On stock MicroPython, connect to the internet and install `omip` once with
`mip` from the [package index](https://lib.omnipython.org):

```python
import mip

mip.install("omip", index="https://lib.omnipython.org", target="lib")
```

Then install libraries with `omip` — unlike stock `mip`, `omip` picks matching
native `.mpy` builds (such as `pngio`, `gifio`, and the audio modules) and
resolves `upstream` dependencies from `micropython-lib`:

```python
import omip

omip.install("omnipython")
```

To install the curated stock libraries compiled as `.mpy` from the package
index, run `omip.install("omnipython-stock")`. This uses about half the flash
of the GitHub source install: approximately 1.08 MB versus 1.97 MB on a
filesystem with 4 KB blocks. You can also install with
`mip.install("omnipython-stock", index="https://lib.omnipython.org", target="lib")`
or run `mcuctl omip omnipython-stock` from your computer. For source from
`main`, use `omip.install("github:PyDevices/omnipython/packages/omnipython-stock")`.

For a board's network connection, see the [Wi-Fi guide](../guides/wifi.md).
The [stack](../stack.md) marks each library "Stock MP" if it installs with
`omip` and imports on stock MicroPython and "OmniPython MP" if it needs
OmniPython firmware. You can also use the ROMFS image below on a board with a
ROMFS partition.

If you copied just `omip.py` onto a stock board, get the board online first
with `network.WLAN`, or use `mcuctl` to install from your computer. If your
board has `wifi_manager`, `omip` can join from its credential files or ask at
the REPL.

### Use ROMFS on stock MicroPython

If your board's stock firmware has a ROMFS partition, you can import the
OmniPython stock libraries from flash without using space in the writable
filesystem. Download `omnipython-stock-<version>-mpy6.romfs` from the
[OmniPython releases](https://github.com/PyDevices/omnipython/releases). Choose
the image matching your firmware's bytecode version. At the board's REPL,
`sys.implementation._mpy & 0xff` gives that version after `import sys`.

The image doesn't hold `pdwidgets` or the `ch422g` and `ili9341` display
drivers, to stay inside the partition. Install `pdwidgets` with
`omip.install("pdwidgets")`; a board's own package installs the drivers it
needs. Everything else in the stock library is in the image.

Run `mpremote romfs query` to check that partition 0 is at least as large as the
download. Deploy the image with either command, replacing `<version>` with the
release version. This replaces the contents of partition 0.

```sh
mcuctl romfs deploy "omnipython-stock-<version>-mpy6.romfs"
# Or use mpremote.
mpremote romfs deploy "omnipython-stock-<version>-mpy6.romfs"
```

After a soft reset, MicroPython mounts the image at `/rom` and finds the
libraries in `/rom/lib`. Run `import omip` and `omip.versions()` to see which
packages the image provides. The image includes the Python implementation of
`pygraphics`. With the default import order, `omip.install("pygraphics")` skips
the install, including selection of a native build for your board. Passing
`force=True` can install a native build to `/lib`, but imports still use the
image's copy while `/rom/lib` comes first on `sys.path`. To import the installed
copy, put its target ahead of `/rom/lib` on `sys.path` before the first import.

Install board configs and optional drivers such as `i80bus` separately when
you need them. For PNG support, install `pngio` on boards with a matching
native build. To update a package from the stock ROMFS image, deploy a newer
image.

## OmniPython firmware

OmniPython firmware for each board, and the command that flashes it, is on the
[firmware downloads page](https://omnipython.org/firmware/). Copy your files
off the board first: the page says when a flash needs an erase.

Bringing up a board for the first time? [Bring up a board](../guides/bring-up-a-board.md)
is the guide: what the firmware already has so you do not install it twice,
how to let the board fetch its own files over Wi-Fi instead of feeding them
down a serial line, and the handful of traps that look like broken hardware.

Install each library family your program uses, such as `wifi_manager` for
Wi-Fi setup or `bledev` for Bluetooth LE. Each package brings its dependencies.

```python
import omip

omip.install("wifi_manager")
```

Install `omnipython` to use `httpserver`, `backends`, `inputevents`, `keycodes`,
`avmp4mux`, `orientation`, `netsockets` and `boardssdp` as top-level imports.
The `httpserver` import first ships in OmniPython 0.11.0.

```python
import omip

omip.install("omnipython")
```

`omnipython.__version__` gives the installed version. On CPython, the
[pip install below](#desktop-with-pip) provides the same imports.

If your writable installation still uses dotted imports, install the current
`omip` and restart the interpreter before updating `omnipython` and the other
installed families together. Pass `pre=True` to `omip.update()` to include
release candidates. If you installed `omnipython-stock`, update that package
to replace its complete set of files.

Board installers live in this repository. Select the matching directory and
install it from GitHub. `omip` finds its library dependencies on the index:

```python
import omip

omip.install("github:PyDevices/omnipython/board_configs/busdisplay/i80/t-display-s3")
```

Each board installer includes its board-specific Python display, touch, and
peripheral drivers. It does not pull optional Python bus fallbacks when the
firmware is expected to provide the hardware interface.

## CircuitPython board

Get the board online first with `wifi.radio`, or install from your computer
with `mcuctl`. On CircuitPython, `omip` also finds Adafruit's libraries, the ones `circup`
installs, compiled for the board's CircuitPython version:

```python
import omip

omip.install("adafruit_display_text")
```

It brings what the library needs too. A name on both the OmniPython index and
Adafruit's bundle comes from the OmniPython index; pass `index=omip.ADAFRUIT`
for Adafruit's. The board can only write its own drive once `boot.py` has made
it writable, and `omip` says how when it isn't.

CircuitPython draws every line the console prints on the board's built-in
screen, and an install prints one for each file. `omip.install` and
`omip.update` take the console off the screen first, so a large install isn't
held up by the drawing. The lines still reach the serial console. To put the
console back on the screen when the install is done:

```python
import board
import displayio

board.DISPLAY.root_group = displayio.CIRCUITPYTHON_TERMINAL
```

On an ESP32-S3 board with an 800 x 480 screen, a 157-file install over Wi-Fi
took about 12 minutes with the console showing and 7 with it off.

## System prerequisites (desktop)

On Debian, Ubuntu or WSL, `python -m venv` needs the venv package first:

```bash
sudo apt install python3-venv
```

On Linux (including WSL), the CPython pip install brings SDL2 on x86-64, Arm64
and 32-bit x86 systems that support the manylinux wheel. If the wheel cannot
load or you use MicroPython's SDL backend, install your distribution's SDL2
runtime, for example `sudo apt install libsdl2-2.0-0` on Debian or Ubuntu.

On macOS, install SDL2 with `brew install sdl2`. On Windows, install
Python from python.org. The window is drawn through Win32 (`WinDisplay`),
and `omnipython-desktop` brings `SDL2.dll` for `SDLDisplay`
(on Arm64, where there's no wheel for it, put `SDL2.dll` beside `python.exe`).

On WSL, `SDLDisplay` defaults to the software renderer to reduce frame time in
WSLg, and you can choose a different renderer with `SDL_RENDER_DRIVER`.

Headless CI should set `SDL_VIDEODRIVER=dummy` and `SDL_AUDIODRIVER=dummy`. For
Linux without X11 or Wayland, install the [`board_configs/sdldisplay/linux_kms`](https://github.com/PyDevices/omnipython/tree/main/board_configs/sdldisplay/linux_kms)
board config, which sets `SDL_VIDEODRIVER=kmsdrm` before SDL initializes; the
host needs an SDL build with KMSDRM support, access to `/dev/dri`, and no
competing DRM master.

| Target | Selection | Use case |
|---|---|---|
| Normal desktop | X11 / Wayland default | Desktop session |
| KMS | `SDL_VIDEODRIVER=kmsdrm` | Direct scanout with no window manager |
| Headless CI | `SDL_VIDEODRIVER=dummy` | Automated tests |

## Desktop with pip

One command installs the complete desktop stack: all portable OmniPython
components, the desktop board configuration, and the bundled utility modules.

```bash
python -m pip install --pre "omnipython-desktop>=0.10.0rc33"
```

`omnipython-desktop` depends on `omnipython`; no extra is required. Verify the
board and utility entry points in a fresh environment:

```bash
python -m venv .venv
. .venv/bin/activate
python -m pip install --pre "omnipython-desktop>=0.10.0rc33"
python -c "import board_config, micropython, omip; print(board_config.__file__)"
```

Install only the portable libraries when no desktop board is wanted:

```bash
python -m pip install --pre "omnipython>=0.10.0rc33"
```

## Install again to update

Installing a package again copies only what changed. A file from the index
stays when the copy on the board matches it. So does a file a package fetches
from a URL, when its `package.json` gives the file's sha256 under
`url_hashes`, as `[path, sha256]` pairs beside `urls`. The OmniPython index
adds them to the apps it publishes. Without one, the file is fetched every
time.

## See what's installed, and take it away

`omip` keeps a record of each package it installs, in a `.omip-installed` folder
inside the library folder, so a board can say which versions it has:

```python
import omip

omip.versions()  # {"omnipython": "0.8.2", "bledev": "0.1.0", ...}
omip.uninstall("bledev")
```

`versions()` also lists what the firmware froze in, from the `firmware_info`
module an OmniPython firmware carries, and where a package is both, it gives the
copy an import finds. `versions().get("omnipython")` is the OmniPython the board
runs. `uninstall` removes a package's files and its record, and leaves what it
needed, since another package may need it too.

## Update what's installed

`outdated` lists each package with a newer release, and `update` installs it:

```python
import omip

for package, have, newest, frozen in omip.outdated():
    print(package, have, "->", newest, frozen or "")
omip.update("bledev", "gt911")
```

Both offer final releases unless you pass `pre=True`, which offers the newest
release of any kind, release candidates and development releases too. `update`
downloads every file before it puts any in place, so a dropped connection
leaves each package as it was, and it checks first that the drive has room for
the new copies beside the old. If the board resets while the copies go in
place, the next `import omip` finishes the job, so a package is never left
half old and half new. A package the firmware froze in is listed with
`frozen` true, and `update` won't install it: its newer release comes with a
firmware update. A package from a stock ROMFS image also has `frozen` true
and needs a newer image. If a release needs a different version of a dependency
carried by the firmware or stock image, `frozen` is a string that names the
dependency and its version. A program that imported a package that `update`
replaced has to restart to run the new copy, and `update` says which packages
it replaced.

## Desktop with MicroPython MIP

This route covers Linux (x86-64 and Arm64), macOS 26 or later on Apple
silicon, and Windows x86-64. For Intel Macs, earlier macOS versions, and
other systems, see [Desktop with pip](#desktop-with-pip).

Download the file for your system from the
[OmniPython releases page](https://github.com/PyDevices/omnipython/releases),
or run [`./bin/fetch_interpreters.sh`](https://github.com/PyDevices/omnipython/blob/main/bin/fetch_interpreters.sh)
from a `omnipython` checkout to fetch the Linux x86-64, Windows and browser files
into `bin/` (it downloads those assets and checks them):

| System | MicroPython | CircuitPython-compatible |
| --- | --- | --- |
| Linux, x86-64 (and WSL) | `micropython` | `circuitpython` |
| Linux, Arm64 (a Raspberry Pi on 64-bit Raspberry Pi OS, for example) | `micropython-linux-aarch64` | none yet |
| macOS 26 or later, Apple silicon | `micropython-macos-arm64` | none yet |
| Windows, x86-64 | `micropython.exe` | `circuitpython.exe` |

The commands below run the interpreter as `micropython`, so give it that name
and put it on your `PATH`. On Linux and macOS, rename the downloaded file
to `micropython`, run `chmod +x micropython` and move it to a folder on
`PATH`, such as `~/.local/bin`; on
a checkout, `bin/` on `PATH` does it for the Linux x86-64 file. On Windows, put
`micropython.exe` in a folder on `PATH`. The Linux and macOS binaries load
SDL2 at run time: install it as
[System prerequisites](#system-prerequisites-desktop) says, with
`sudo apt install libsdl2-2.0-0` on Linux or `brew install sdl2` on macOS. If
macOS refuses to open a file your browser downloaded, run
`xattr -d com.apple.quarantine micropython` on it.

Then create a ready-to-use workspace in the default user library location:

```bash
# Linux and macOS
mkdir -p ~/.micropython && cd ~/.micropython
micropython -m mip install --target lib \
  --index https://lib.omnipython.org \
  github:PyDevices/omnipython/board_configs/desktop
```

```bat
REM Windows (cmd.exe)
mkdir "%USERPROFILE%\.micropython" && cd "%USERPROFILE%\.micropython"
micropython.exe -m mip install --target lib ^
  --index https://lib.omnipython.org ^
  github:PyDevices/omnipython/board_configs/desktop
```

The desktop raw-GitHub installer depends on the indexed `omnipython-desktop`
package. Installing into an arbitrary directory instead works the same way:

```bash
micropython -m mip install \
  --index https://lib.omnipython.org \
  github:PyDevices/omnipython/board_configs/desktop
```

Use `--target lib` when installing into a workspace whose import path expects a
`lib/` directory. Add `--no-mpy` when the same tree must be readable by
CircuitPython or CPython.

`micropython` already has OmniPython and the desktop board config frozen in,
so this adds only the extras for other hosts; `omip` does the same install,
and says which parts it skips because they're frozen:

```bash
micropython -c "import omip; omip.install('github:PyDevices/omnipython/board_configs/desktop', target='lib')"
```

To start Home, the app launcher, from that folder, install it and run it:

```bash
cd ~/.micropython
micropython -c "import omip; omip.install('github:PyDevices/apps/apps/home', target='.')"
micropython -c "import applibs.app; applibs.app.run()"
```

Home opens in a window and runs until you close it.

`circuitpython` has OmniPython frozen in but not the board config, and has no
network to fetch it with, so install for it with `micropython`, adding
`--no-mpy`: CircuitPython can't load MicroPython's `.mpy` files. Both
interpreters read `~/.micropython/lib`, so if you use both, install there with
`--no-mpy`, or give each its own folder.

## Freezing OmniPython into one binary

If you want a single `micropython.exe` (or board image) that runs with nothing
installed, freeze OmniPython into it with omnipython-builds' `build.py`.
Its `omnipython` variant also freezes the universal desktop board config:

```bash
build.py --port windows --variant omnipython --modules omnipython,<your app>
```

[`manifest.py`](https://github.com/PyDevices/omnipython/blob/main/manifest.py) freezes everything in `lib/`;
[`board_configs/desktop/manifest.py`](https://github.com/PyDevices/omnipython/blob/main/board_configs/desktop/manifest.py)
freezes the desktop board config and the pure-Python SDL2 and Win32 bindings.
A `board_config.py` beside your script still wins over the frozen one. For a
board image, freeze `lib/` only and install the board's own config.

(replace-a-frozen-omip)=
### Replace a frozen omip

Frozen modules come before `lib` on `sys.path`, so a frozen OmniPython shadows
any copy installed with `mip`, and updating it means rebuilding. The board's
root comes before them, though, so one module can be replaced without a
rebuild by installing it there. That's how to get a newer `omip` onto firmware
that has one frozen in:

```python
import mip

mip.install("github:PyDevices/omnipython/lib/omip.py", target="/")
```

Joining Wi-Fi is still left to the firmware's `wifi_manager`. An older one, with
no `connect_repl()`, joins the networks it knows and never asks for a new one.
Run `wifi_manager.connect()` to add a network, then install.

From then on `import omip` finds the copy in the root. Asking a frozen `omip`
to install itself skips it, since the copy it would put in `lib` would never
run.

The same goes for a Python package that stands in for a module some firmware builds in.
pygraphics is one: boards whose firmware has the C module skip the Python package, and
`omip.install("pygraphics")` says so, while a board without it gets the package. Pass
`force=True` to install it anyway.

On stock MicroPython, `omip` gives pygraphics the native module, compiled C
built for the board's architecture, when there's one: xtensawin (ESP32,
ESP32-S2 and S3), rv32imc (ESP32-C3, C6 and P4), armv6m (RP2040),
armv7emsp (Cortex-M4 boards, and RP2350 from MicroPython v1.30.0; Cortex-M7
boards load it too), and x64 for the unix port. Before v1.30.0, RP2350 boards
and the MIMXRT boards that report armv7emsp get armv6m instead: their firmware
can't load hard-float code. It says which it installed:

```text
Selected pygraphics native, built for xtensawin (.mpy 6.3)
```

A board none fits, or a firmware of another `.mpy` version, gets the Python
package and a line that says so. `mcuctl omip` makes the same choice from the
computer. Use `mpy=False` to ask for source where it is available.

If the Python files would replace or shadow a native `.mpy` on disk, omip
stops before installing anything. On MicroPython this includes installing a
folder of the same name. To let the Python version take over, name the package
that supplies it and pass `force=True`. If a folder already on disk will load
ahead of a newly installed `.mpy`, omip names the folder in a warning.

On a microcontroller, omip also refuses packages marked desktop-only, such as
`omnipython-desktop`. Use `force=True` to allow them when testing.

On MicroPython and CircuitPython, omip checks the firmware modules and features
each package needs before copying files. If the package you named needs a
missing feature, omip stops. If a dependency needs a missing feature, omip
prints which one it skipped and installs the rest. Use firmware that provides
the feature, or pass `force=True` to install packages that need it. On ESP32,
omip warns when a package needs a larger block of executable heap than is
currently free and carries on with the install.

## Connected-device installation

`mpremote` can perform the same hardware-board install without running `mip`
on the device:

```bash
mpremote mip install \
  --index https://lib.omnipython.org \
  github:PyDevices/omnipython/board_configs/busdisplay/i80/t-display-s3
```

The recommended hosted-interpreter search paths keep frozen firmware modules ahead
of workspace fallbacks:

```bash
export MICROPYPATH=".:.frozen:lib:utils:~/.micropython/lib:/usr/lib/micropython"
export PYTHONPATH=".:lib:utils"
```

```bat
REM Windows (cmd.exe)
set MICROPYPATH=.;.frozen;lib;utils;%USERPROFILE%\.micropython\lib
set PYTHONPATH=.;lib;utils
```

This keeps the unix port's default search order — `.frozen`, then
`~/.micropython/lib`, then `/usr/lib/micropython` — and adds `.`, `lib/` and
`utils/` so a workspace runs from any directory. It is also why installing
the CPython [`micropython.py`](https://github.com/PyDevices/omnipython/blob/main/utils/micropython.py) compatibility module is harmless on MicroPython:
`.frozen` resolves first.
