# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Universal non-MCU board configuration (desktop / Jupyter / PyScript)."""

import sys

from boarddev import env_bool, env_float, env_get, env_int
from displaydev.auto import AutoDisplay

# A browser page keeps the phone-shaped panel that fits beside its controls;
# every other host opens a 7" landscape panel.
_BROWSER = sys.platform in ("webassembly", "emscripten")
_width = env_int("OMNIPYTHON_WIDTH", 320 if _BROWSER else 800)
_height = env_int("OMNIPYTHON_HEIGHT", 480)
_rotation = env_int("OMNIPYTHON_ROTATION", 0)


def _in_notebook():
    try:
        get_ipython()  # noqa: F821
    except NameError:
        return False
    return True


# Maximised, the panel is the window's client area divided by the scale,
# rounded down, turned the way WIDTH and HEIGHT say; on Android, the screen
# less its system bars. It is the default on Windows, Linux and Android. A width or
# height you give asks for a fixed window instead. A browser page or a
# notebook cell has a fixed frame, and a headless SDL run has no window to
# maximise, so those keep the size unless you set OMNIPYTHON_MAXIMIZED=1.
_FILLS = (
    sys.platform in ("win32", "linux", "android")
    and not _in_notebook()
    and (env_get("SDL_VIDEODRIVER") or "").lower() not in ("dummy", "offscreen")
    and not (env_int("OMNIPYTHON_WIDTH", 0) or env_int("OMNIPYTHON_HEIGHT", 0))
)
_maximized = env_bool("OMNIPYTHON_MAXIMIZED", _FILLS)

# Maximised with no OMNIPYTHON_SCALE, the window picks the largest whole
# scale that keeps the panel at least 800x480, and 1 at the least. A scale
# you set always wins, and a fixed window opens at 2.
if _maximized and not env_get("OMNIPYTHON_SCALE"):
    _scale = None
else:
    _scale = env_float("OMNIPYTHON_SCALE", 2.0)

display_drv = AutoDisplay(
    width=_width,
    height=_height,
    rotation=_rotation,
    scale=_scale,
    maximized=_maximized,
    title="{} on {}".format(sys.implementation.name, sys.platform),
)

# The browser host can supply the panel shape along with its dimensions.
if _BROWSER and env_get("OMNIPYTHON_ROUND") is not None:
    display_drv.round = env_bool("OMNIPYTHON_ROUND")

host_read = display_drv.get_events

display_drv.fill(0)

from board_peripherals import PERIPHERALS, load_peripherals

load_peripherals(globals())
