# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Universal non-MCU board configuration (desktop / Jupyter / PyScript)."""

import sys

from boarddev import env_bool, env_float, env_int
from displaydev.auto import AutoDisplay

# A browser page keeps the phone-shaped panel that fits beside its controls;
# every other host opens a 7" landscape panel.
_BROWSER = sys.platform in ("webassembly", "emscripten")
_width = env_int("OMNIPYTHON_WIDTH", 320 if _BROWSER else 800)
_height = env_int("OMNIPYTHON_HEIGHT", 480)
_rotation = env_int("OMNIPYTHON_ROTATION", 0)
_scale = env_float("OMNIPYTHON_SCALE", 2.0)
# Open maximised, the panel the window's whole client area: on Windows at
# scale 1 (WIDTH, HEIGHT and SCALE are then ignored), on Android the screen
# less its system bars, at SCALE, turned the way WIDTH and HEIGHT say. An
# Android phone fills its screen unless you give it a size.
_ANDROID_FILL = sys.platform == "android" and not (
    env_int("OMNIPYTHON_WIDTH", 0) or env_int("OMNIPYTHON_HEIGHT", 0)
)
_maximized = env_bool("OMNIPYTHON_MAXIMIZED", _ANDROID_FILL)

display_drv = AutoDisplay(
    width=_width,
    height=_height,
    rotation=_rotation,
    scale=_scale,
    maximized=_maximized,
    title="{} on {}".format(sys.implementation.name, sys.platform),
)

host_read = display_drv.get_events

display_drv.fill(0)

from board_peripherals import PERIPHERALS, load_peripherals

load_peripherals(globals())
