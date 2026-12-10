# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""
Board configuration for PyScript.
"""

from boarddev import env_int
from displaydev.pyscriptdisplay import PSDisplay

width = 320
height = 480

width = env_int("OMNIPYTHON_WIDTH", width)
height = env_int("OMNIPYTHON_HEIGHT", height)

display_drv = PSDisplay("display_canvas", width, height)

host_read = display_drv.get_events

display_drv.fill(0)

from board_peripherals import PERIPHERALS, load_peripherals

load_peripherals(globals())
