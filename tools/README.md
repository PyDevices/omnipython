# OmniPython `tools/`

Developer diagnostics and package-release smoke tests owned by the portable
OmniPython core.

| Script | Purpose |
|---|---|
| [`input_probe.py`](input_probe.py) | Core displaydev/appdev keyboard and keypad diagnostics |
| [`measure_remote_tap.py`](measure_remote_tap.py) | Times a browser tap on a remote display until its result is painted (needs Playwright) |
| [`test_timers.py`](test_timers.py) | Public multimer timer probe for any supported interpreter |
| [`ps_debug.py`](ps_debug.py) | Headless CDP console, network request, and WASM error diagnostic probe |
| [`ps_shot.py`](ps_shot.py) | Timed headless browser screenshot runner with process watchdog |
| [`test_pypi_standalone.sh`](test_pypi_standalone.sh) | Isolated PyPI import checks for core distributions; `--desktop` adds host backends |
| [`libbuild.py`](libbuild.py) | Builds the package library: a `mip` index of every package this repository publishes and the ones [`lib-lock.json`](../lib-lock.json) pins, and the tree a firmware build `require()`s them from |

From the repository root:

```bash
python tools/input_probe.py --selftest
micropython tools/input_probe.py --selftest

python tools/test_timers.py
micropython tools/test_timers.py
circuitpython tools/test_timers.py

python tools/ps_debug.py http://127.0.0.1:8000/gallery/pyscript/harness.html?modules=bouncing_balls
python tools/ps_shot.py http://127.0.0.1:8000/gallery/pyscript/harness.html?modules=bouncing_balls 3

./tools/test_pypi_standalone.sh
./tools/test_pypi_standalone.sh --desktop
```

The cross-interpreter timer runner and LVGL-specific input diagnostics remain in
the sibling `gallery` integration repository.

## The package library

[`libbuild.py`](libbuild.py) needs Python 3.11 or later, `git`, and `mpy-cross`
(`pip install mpy-cross`). From the repository root:

```bash
python tools/libbuild.py build --out build/lib
python -m http.server -d build/lib/index 8000
```

Then, on a board or the unix port, install from it:

```python
import mip
mip.install("omnipython", index="http://192.168.1.10:8000")
```

A first build clones the pinned repositories and downloads their native
modules, so it needs the network and takes several minutes (over 3 on a
12-core computer). Give any script that runs it a timeout of 10 minutes or
more.

`tests/test_stock_romfs.py` checks the stock ROMFS image on a unix MicroPython
with no OmniPython frozen in. Set `OMNIPYTHON_MICROPYTHON` to such a build: a
frozen copy of a module is imported ahead of the image's, and the test fails
on it.

`build/lib/index` is what `mip` reads; `build/lib/library` holds one folder
per package with its `manifest.py`, so a firmware manifest can take a package
from it:

```python
add_library("omnipython-lib", "/path/to/build/lib/library")
require("omnipython", library="omnipython-lib")
```

What goes in each package comes from [`mip-split.toml`](../mip-split.toml)
and each top-level package's `manifest.py`. The packages from other
repositories (palettes, pdwidgets, pygraphics, audioinstruments, audioeffects)
are cloned at the tags [`lib-lock.json`](../lib-lock.json) names; pass
`--source palettes=../palettes` to build one from a local checkout instead.

`lib-lock.json` pins the exact package versions the All Apps page is built from
and an omnipython release carries. It doesn't decide what the package index
serves: that is the latest published release of every package.

A pin marked `"bundle": true` (applibs, from the apps repository) is one
package holding every folder of that repository's `lib/` with an
`__init__.py`, each under its own import name. It requires what each folder's
own `manifest.py` require()s, so a folder added there is in the next build with
nothing to edit here. A firmware can freeze some of it, and what those need:
`require("applibs", library="omnipython-lib", packages=("applibs.app", "applibs.ui"))`.

A package that requires one of micropython-lib's (the board configs that
need `sdcard`, say) is built without it, and the build says so: install the
upstream package from micropython-lib's index first. `--upstream-lib PATH` includes it from a
micropython-lib checkout instead.

To check a build against another index, file hash by file hash:

```bash
python tools/libbuild.py compare build/lib/index https://lib.omnipython.org
```

`--base-url` writes an `index.html` that shows the address the index is served
from, and `python tools/libbuild.py build --help` lists the rest.
