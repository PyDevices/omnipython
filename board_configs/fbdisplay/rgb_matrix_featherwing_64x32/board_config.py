# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Adafruit RGB Matrix FeatherWing 64x32 — MicroPython (Feather ESP32-S3)"""

from machine import Pin
import rgbmatrix

from displaydev.fbdisplay import FBDisplay

matrix = rgbmatrix.RGBMatrix(
    width=64,
    height=32,
    bit_depth=4,
    rgb_pins=(Pin(6), Pin(5), Pin(9), Pin(11), Pin(10), Pin(12)),
    addr_pins=(Pin(8), Pin(14), Pin(15), Pin(16)),
    clock_pin=Pin(13),
    latch_pin=Pin(38),
    output_enable_pin=Pin(39),
)

display_drv = FBDisplay(matrix, width=64, height=32)

from board_peripherals import PERIPHERALS, load_peripherals

load_peripherals(globals())
