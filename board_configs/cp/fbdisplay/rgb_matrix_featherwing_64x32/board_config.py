# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Adafruit RGB Matrix FeatherWing 64x32 HUB75 — CircuitPython"""

import board
import displayio
import rgbmatrix

from displaydev.fbdisplay import FBDisplay

displayio.release_displays()

matrix = rgbmatrix.RGBMatrix(
    width=64,
    height=32,
    bit_depth=4,
    rgb_pins=[board.D6, board.D5, board.D9, board.D11, board.D10, board.D12],
    addr_pins=[board.A5, board.A4, board.A3, board.A2],
    clock_pin=board.D13,
    latch_pin=board.RX,
    output_enable_pin=board.TX,
)

display_drv = FBDisplay(matrix, width=64, height=32)

from board_peripherals import PERIPHERALS, load_peripherals

load_peripherals(globals())
