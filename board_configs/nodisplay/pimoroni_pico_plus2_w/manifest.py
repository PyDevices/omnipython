# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# The pimoroni_pico_plus2_w board package: what mip.install("pimoroni_pico_plus2_w") brings.
metadata(
    description="board_peripherals for the Pimoroni Pico Plus 2 W, on MicroPython",
    version="0.1.0",
)

require("omnipython")
require("boarddev")
require("keypad_gpio")

module("board_peripherals.py")
