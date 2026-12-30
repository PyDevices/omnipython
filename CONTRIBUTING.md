# Contributing

## Where things are

| Path | What it holds |
|---|---|
| [board_configs/](board_configs/) | MicroPython board configurations; CircuitPython boards are under [board_configs/cp/](board_configs/cp/). |
| [drivers/](drivers/) | Bus, display, touch, input, codec, sensor, power and storage drivers. |
| [lib/](lib/) | Source for the OmniPython library families (`displaydev`, `audiodev`, `appdev`, `multimer`, `bledev` and the rest). |
| [utils/](utils/) | Desktop helpers that ship in `omnipython-desktop` (`mdns`, `micropython`, `_sdl2`, `uwin32` and more). |
| `packages/usb/usb-core/`, `usb-host-*/`, `usb-device-*/` | The USB packages ([docs/guides/usb.md](docs/guides/usb.md)). |
| [packages/palettes/](packages/palettes/), [packages/pdwidgets/](packages/pdwidgets/), [packages/midiports/](packages/midiports/), [packages/endpointkit/](packages/endpointkit/), [packages/vtterm/](packages/vtterm/) | Packages that publish on their own, each with its own README. |
| [docs/](docs/) | The documentation site's source. |
| [tests/](tests/) | Unit tests for the libraries. |

## Package versions

Set `version="0.0.0"` in a manifest for a package released with OmniPython.
Freezing that manifest directly from a checkout stamps `0.0.0`. To freeze with
the release version, build the library with `python tools/libbuild.py build --tree-only --out build/lib`
and require the package from `build/lib/library`. The root manifest freezes all of
`lib/` together at the root `VERSION` for firmware that uses that layout.

Palettes and pdwidgets read their own `VERSION` files in their manifests.
Stock mip reads `package.json` for GitHub installs. The `bledev_hid` installer
uses it to fetch Adafruit's HID modules at a pinned tag alongside the local
media-key module, so it has no standalone freeze manifest.

In a `package.json` you write by hand, list a micropython-lib package under both
`deps`, for stock mip, and `upstream`, so omip skips it on CircuitPython.

## Run the tests

```bash
SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy python -m unittest discover -s tests -v
```

[tests/README.md](tests/README.md) says what each test covers.

## Build the docs

```bash
pip install -r docs/requirements.txt
sphinx-build -W --keep-going -b html docs _site
```

`-W` fails on any warning, as Read the Docs does. The API pages under
`docs/reference/` are generated on every build; don't edit or commit them.

## Add a board or a driver

You can add a board or a driver even if nobody else has the hardware. It
publishes as soon as it merges, to the **untested** index, and moves to the
main index when someone runs its smoke test on the real board.

### A board

A board config is a folder under `board_configs/` (MicroPython; CircuitPython
configs live under [`board_configs/cp/`](board_configs/cp/) and aren't packages). Its folder name
is its package name, so pick one that says what the board is
(`esp32-s3-touch-lcd-4_3`), and that micropython-lib doesn't already use.

The folder holds `board_config.py`, usually `board_peripherals.py` (the
[board peripherals contract](docs/boards/board-contract.md)), and a
`manifest.py` saying what the package installs:

```python
metadata(description="Waveshare ESP32-S3-Touch-LCD-4.3: 800x480 RGB, GT911 touch", version="0.1.0")

require("omnipython")
require("ch422g")
require("gt911")
require("sdcard")  # micropython-lib's

module("board_config.py")
module("board_peripherals.py")
```

`require()` every driver your files import, by its package name, plus
`omnipython`, or `omnipython-desktop` for a desktop host. A package from
micropython-lib (`sdcard`, `bmi270`, `aioble`) can be required too: firmware
builds freeze it, and on stock MicroPython you install it from
micropython-lib's index first (below). List every `.py` in the folder with
`module()`.

If the config uses something new in OmniPython's own libraries, such as an
argument `displaydev` only lately takes, say which OmniPython it needs:
`require("omnipython", version=">=0.8.3")`. Firmware freezes those libraries,
and a frozen copy runs ahead of one in `/lib`, so on an older firmware the
config would fail at boot and leave the screen dark. With the version given,
`omip` refuses the install on that board and says which firmware it needs.
Board configs publish when they merge, over the last release, so
`libbuild.py check` fails while no release has that version: merge it once one
does.

Then write its GitHub installer, the `package.json` beside it, with
`python tools/libbuild.py installers`. Don't edit that file by hand.

### A driver

Put the module under `drivers/<kind>/` (`touch/`, `display/`, `imu/`...) and
add a table for it to [`drivers/drivers.toml`](drivers/drivers.toml), named
by the module:

```toml
[gt911]
version = "0.1.0"
description = "GT911 capacitive touch controller"
modules = ["touch/gt911.py"]
# requires = ["digitalio"]   # other driver packages it imports
```

A driver copied from micropython-lib belongs there, not here: require
upstream's package instead. When you fix a driver, bump its `version`. Every
board that uses it gets the fix; nothing else has to change.

### What CI checks

Before you push, run the same check CI runs:

```bash
python tools/libbuild.py check
python tools/libbuild.py installers --check
```

It fails on a `require()` that names no package here or in micropython-lib,
on a package name micropython-lib already uses, on a driver a board imports
but doesn't require, on a `.py` in a board folder its manifest leaves out, on
a driver file that's in no package, and on a stale `package.json`. To build
the index itself (`pip install mpy-cross` first):

```bash
python tools/libbuild.py build --out build/lib --base-url http://YOUR-PC:8000
python -m http.server -d build/lib/index 8000
```

### Installing one that isn't tested yet

Untested packages are served from the `untested` folder of the index, which
also holds everything they depend on. On the board:

```python
import mip
mip.install("sdcard")   # only if the board package requires a micropython-lib package
mip.install("esp32-s3-touch-lcd-4_3", index="http://YOUR-PC:8000/untested")
```

### Marking a board tested

With the board package installed on the board, run its smoke test:

```bash
python tools/mark_tested.py esp32-s3-touch-lcd-4_3 -d ws://my-board.local \
    --hardware "Waveshare ESP32-S3-Touch-LCD-4.3"
```

It checks that `board_config` imports, the display draws, touch reads, and
each peripheral in `PERIPHERALS` answers. `usb_device`, `usb_midi` and `can` are
skipped by default, since on some boards they take the USB console away
(`usb_midi` re-enumerates the port as a MIDI device). A role that
would put the board to sleep or reset it, such as `sleep`, is never called;
the test only checks that it is there. Skip a peripheral you can't attach (an
empty SD slot) with `--skip sdcard`. Skipped roles are written down. When every check passes it writes `tested.json` in
the board's folder. Open a pull request with that file: once it merges, the
board and the drivers it uses publish to the main index.

`-d` is anything mcuctl takes (`ws://HOST`, `COM5`, `/dev/ttyACM0`). A
CircuitPython board config goes by its index name, `cp-` and its folder
(`python tools/mark_tested.py cp-qualia_tl040hds20 -d COM5 --hardware ...`),
runs the same checks, and gets its `tested.json` beside its `package.json`.
For a desktop config, `--local path/to/micropython --path <install folder>` runs it
on a desktop interpreter.

## Rules the libraries keep

These hold the design together. Some are checked by a test or by `libbuild.py check`; the rest are only caught in review.

**Board configs**

- A MicroPython board is `board_config.py` (the hardware the UI needs, built at boot) plus `board_peripherals.py` (`PERIPHERALS`, lazy factories, and `load_peripherals(globals())` from `boarddev`). Pin wiring for the lazy extras lives in those factories.
- A CircuitPython config under `board_configs/cp/` has no `manifest.py`, and no `board_peripherals.py` unless a role needs setup the native `board` module doesn't do (a codec, a power chip). That file never does `from board_config import ...`. `board_config.py` provides `display_drv`, the eager input hardware and the neutral read aliases (`touch_read`, `keypad_read`, `encoder_read`). Non-UI peripherals stay on `board` and CircuitPython's libraries. See [the contract](docs/boards/board-contract.md). A config named `<board>_<display>` that imports a module from its board's own folder, `<board>`, as the DEV-KIT's display configs take `board_peripherals`, installs that file with it; importing one from any other board's folder stops `installers`.
- A board config never creates an `appdev.App` or any traffic controller.
- Don't copy a micropython-lib driver into `drivers/`; `require()` upstream's package. Use `machine.SDCard` for SDMMC and SDIO, upstream's `sdcard` for SPI chip-select paths (`sdcard_nrf` on the nRF52).
- Use `require("omnipython")` or require the family you use. Keep the file list for `lib/` in the family manifests.
- A board config runs on the firmware that's out, or its manifest names the OmniPython it needs with `require("omnipython", version=">=X")` (checked by `libbuild.py check` against the last release).

**Package names and what ships**

- Put a family's source in `lib/` and its `manifest.py` in `packages/<name>/`. Use `base_path="../../lib"` and list the files with `module()` or `package()`. Use `require()` for dependencies and keep the dependency graph acyclic.
- Give a MIP package the same name as its import where possible, such as `displaydev` and `wifi_manager`. Import the modules installed by `omnipython` directly, such as `httpserver`, `boardssdp` and `inputevents`. The `omnipython` package provides the release version. PyPI distributions keep their `omnipython-*` naming.
- The `omnipython` MIP package depends on `boarddev` and `multimer`. Declare each additional family an app or board uses, such as `displaydev` for a display driver or `bledev` for Bluetooth LE.
- List host backends from `lib/` in [`mip-split.toml`](mip-split.toml). `omnipython-desktop` ships them with `utils/` and depends on `omnipython`. A standalone package's `host-only` modules ship as `<name>-desktop` and come with `omnipython-desktop`. Run `libbuild.py check` to catch missing or overlapping family files.
- The index stamps library families and standalone packages with the repository's `VERSION`. Palettes and pdwidgets keep their own versions.
- Don't rename the GitHub repository: MIP URLs and the docs pin its name.

**Imports**

- `displaydev/__init__.py` and the display backends never import `displaydev.auto`, and `AutoDisplay` is reachable only as `displaydev.auto.AutoDisplay`. A test enforces it.
- `bledev/__init__.py` and the BLE backends never import `bledev.auto`.
- The `multimer._src_*` wake sources are private to the dispatcher, which picks one when the first timer is armed. Nothing else imports them, and `import multimer` touches no host mechanism. There is one public `Timer` ([how it works](docs/how-it-works/multimer-internals.md)).

## Releases

A release runs from this repository's workflows. Run **Prepare release** with
the new version: it opens a pull request that sets `VERSION` and writes the
changelog. Merge it, then run **Tag release**, which tags `vX.Y.Z` and
publishes. This section covers what a release produces.

One published GitHub Release named `vX.Y.Z` publishes every artifact generated
from this repository with version `X.Y.Z`. `VERSION` must already contain that
same version.

### Dependency floors

Edit [the dependency floors](requirements/dependency-floors.json), then run
`python tools/dependency_floors.py` to refresh desktop requirements, CI
requirements, pdwidgets metadata and the install commands. Include those
changes in your pull request. Run `python tools/dependency_floors.py --check`
to check that each copy agrees.

In **Prepare release**, you can pass a JSON object such as
`{"omnipython-pygraphics": "0.4.1"}` in the optional **floors** field. The
release pull request includes the new floors and their generated copies for
review. The `omnipython` key covers the core install examples, while
`pdwidgets-core` sets the minimum OmniPython version in the pdwidgets wheel.
The package versions still follow their own release workflows.

### Generated products

Exactly two PyPI distributions build from this repository, both assembled
by
[`dotgithub/scripts/build_omnipython_python_distributions.py`](https://github.com/PyDevices/.github/blob/main/scripts/build_omnipython_python_distributions.py):

- `omnipython` copies in every top-level module or package under `lib/`
  as one distribution. There is no include
  list — adding a component under `lib/` adds it to `omnipython` on the next
  release automatically.
- `omnipython-desktop` depends on `omnipython==X.Y.Z` and on each requirement in
  [`utils/requirements.txt`](utils/requirements.txt) (zeroconf, for `mdns`),
  and additionally copies in every module discovered under `utils/` plus the
  desktop board config directory ([`board_configs/desktop`](board_configs/desktop)). Utilities do not get their own
  distributions.

### Interpreters on releases

A release, final (`vX.Y.Z`) or pre-release (`vX.Y.Z.devN`, `vX.Y.ZrcN`), also gets fresh desktop interpreters as release
assets, built by
[`release-interpreters.yml`](.github/workflows/release-interpreters.yml):
`micropython`, `micropython-linux-aarch64`, `micropython-macos-arm64`,
`micropython.exe`, `micropython.mjs`, `micropython.wasm`,
`circuitpython` and `circuitpython.exe`, each built with one module list,
every OmniPython module, with this release's `omnipython` frozen in (the two
CircuitPython builds leave out a module that declares it doesn't build there
yet, and the build log says which), plus an `interpreters.json` listing each file's sha256,
size and version.
[`bin/fetch_interpreters.sh`](bin/fetch_interpreters.sh) downloads the
newest set, from a pre-release or a final, and checks each file's size and
sha256 against the release and that manifest before it replaces anything in
`bin/`; it stops and names the file on any mismatch. Name a tag to take that
release's set, or `--dir` to put the files somewhere else. To rebuild without releasing,
run the workflow by hand from the Actions tab: it keeps the files as a run
artifact and attaches nothing unless you tick "attach" with a release tag, which also
rebuilds and attaches to a release that was published without them. The
recipe is [`scripts/release_interpreters.sh`](scripts/release_interpreters.sh).

#### The sources are pinned

What you download from a release must be what that release built, so the
interpreters are made from fixed commits, never from a branch tip.
[`scripts/release_interpreters/sources.lock`](scripts/release_interpreters/sources.lock)
names the commit of `omnipython-builds` (the build script, its patches, and
its own locks for MicroPython, the toolchains and every module) and of
`omnipython-lvgl`. `interpreters.json` records every commit that went in:
this release's `omnipython`, the two pins, the MicroPython commit, the
CircuitPython version and each module's commit, with `"pinned": true` when the
build used exactly the pins. A run that attaches always does; to try another
`omnipython-builds` or `omnipython-lvgl`, name it in the two inputs of a
manual run, which then attaches nothing.

**Before you cut a release that should carry newer sources, move the pins:**

```bash
python3 scripts/release_interpreters/sources.py bump
git diff scripts/release_interpreters/sources.lock   # check what moved
```

Commit that change in a pull request; its checks build all four interpreters
from the new pins. The workflow prints a warning on every run whose pin is
behind its repository's default branch, but never fails on it, because
holding a pin back is sometimes right. `bump --dry-run` shows what would move.
The interpreter versions are whatever the pinned `omnipython-builds` builds,
so a MicroPython or CircuitPython pre-release in its locks reaches the
interpreters as it is; the manifest's `version` fields say which. The
release's notes say so too: the workflow ends them with one line naming the
MicroPython and CircuitPython the interpreters are built on, marked "(a
preview)" when either is not a release
([`notes.py`](scripts/release_interpreters/notes.py), which reads the line
from `interpreters.json`). Attaching again replaces that line.

All internal PyPI requirements use exact `==X.Y.Z` pins. MIP meta-package
requirements intentionally resolve `latest`, while each generated manifest
records `X.Y.Z` as its own version.

### Board installers

Each board config and each driver is a package of the library index that
[`tools/libbuild.py`](tools/libbuild.py) builds: a board's `manifest.py` requires its driver
packages (listed in [`drivers/drivers.toml`](drivers/drivers.toml)) and
`omnipython`, and mip installs them as `deps` from the same index. A board with
a `tested.json` publishes to the main index with the drivers it uses; every
other one is in the index's `untested/` folder, which holds everything.
[Add a board or a driver](#add-a-board-or-a-driver) has the commands.

Until that index is served, a board also installs straight from GitHub with
the `package.json` beside its manifest, which `python tools/libbuild.py
installers` writes. Optional Python bus fallbacks are not pulled:
firmware-provided `i80bus`, `i2cbus` and `spibus` take precedence. `python
tools/libbuild.py check` and `installers --check` validate every board and
driver package.

### The library index

Every release also asks the library index to rebuild. A `vX.Y.Z` release, a
pre-release included, and a `palettes-vX.Y.Z` or `pdwidgets-vX.Y.Z` release
each send [PyDevices/lib](https://github.com/PyDevices/lib) a request naming
the tag. It records the tag, builds every package with [`tools/libbuild.py`](tools/libbuild.py)
from the releases it has recorded, and serves the result from GitHub Pages at
`https://lib.omnipython.org`. The library index takes pre-releases, so its
`latest` can be a release candidate. A board installs from it with
`omip.install("omnipython")`.

`lib-lock.json` pins the other repositories' releases that the index builds
from. [`scripts/move_locks.py`](https://github.com/PyDevices/omnipython-builds/blob/main/scripts/move_locks.py)
in omnipython-builds moves its rows to their newest published releases:
`python3 <omnipython-builds checkout>/scripts/move_locks.py --library-lock lib-lock.json`
(add `--dry-run` to preview). The order that keeps the firmware locks in step
is in [omnipython-builds' CONTRIBUTING](https://github.com/PyDevices/omnipython-builds/blob/main/CONTRIBUTING.md#move-both-locks-to-the-newest-releases).

Boards and drivers don't wait for a release. A merge to `main` that touches
`board_configs/` (a `tested.json` included) or `drivers/` runs
[`publish-lib-boards.yml`](.github/workflows/publish-lib-boards.yml), which
sends the library index a `boards` request naming the merge commit. The index
takes those two folders from that commit and everything else from the last
`vX.Y.Z` release, so the new board file is live a few minutes after the merge
while `omnipython` itself keeps its released version. A board's version is still
the repository's, so the file hashes in its `package.json` tell two builds
apart. The next release clears the commit. A merge that touches neither folder
sends nothing. If the combination doesn't build, the index's run fails and the
index stays as it was; the fix is another merge.

### PyScript filesystem

[`omnipython-desktop.toml`](omnipython-desktop.toml) is a generated, committed filesystem mapping that
tracks `main`. It contains the complete Python payload of the desktop package
with explicit `/lib/...` destinations. CI fails if any discovered `lib/` or
`utils/` source, or one of the fixed desktop board files, is missing or stale.

### Before you release

Confirm the generated package set is what you expect — adding or removing a
publishable entry under `lib/` or `utils/` changes the next release
automatically — then run Prepare release as above.

Published PyPI files and MIP releases are immutable in practice; publish a
new version to correct a release.
