# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""LilyGO T-Display-S3 170x320 ST7789 I80 — CircuitPython

For CircuitPython's lilygo_tdisplay_s3 board definition, or a
CircuitPython-compatible build of it. Its board.c starts the panel as
board.DISPLAY; this config releases that display and drives the same panel
with the same orientation as the MicroPython config in
busdisplay/i80/t-display-s3, so drawing code sees one screen on both
interpreters.
"""

import time

import board
import digitalio
from displayio import release_displays
from paralleldisplaybus import ParallelBus
from st7789 import ST7789


release_displays()

# The panel's power rail and reset line; kept as module names so the pins
# stay driven.
display_power = digitalio.DigitalInOut(board.LCD_POWER_ON)
display_power.switch_to_output(value=True)
display_reset = digitalio.DigitalInOut(board.LCD_RST)
display_reset.switch_to_output(value=True)
time.sleep(0.1)
display_reset.value = False
time.sleep(0.1)
display_reset.value = True

display_bus = ParallelBus(
    data_pins=[
        board.LCD_D0,
        board.LCD_D1,
        board.LCD_D2,
        board.LCD_D3,
        board.LCD_D4,
        board.LCD_D5,
        board.LCD_D6,
        board.LCD_D7,
    ],
    command=board.LCD_DC,
    chip_select=board.LCD_CS,
    write=board.LCD_WR,
    read=board.LCD_RD,
    frequency=15_000_000,  # pixels go missing at the bus's 30 MHz default
)

display_drv = ST7789(
    display_bus,
    width=170,
    height=320,
    colstart=35,  # the 170 columns sit in the middle of the controller's 240
    rowstart=0,
    rotation=0,
    mirrored=True,  # this table's rotation 0 is MADCTL 0, then the BGR bit
    color_depth=16,
    bgr=True,
    reverse_bytes_in_word=True,
    invert=True,
    brightness=1.0,
    backlight_pin=board.LCD_BCKL,
    backlight_on_high=True,
)

from board_peripherals import PERIPHERALS, load_peripherals

load_peripherals(globals())
