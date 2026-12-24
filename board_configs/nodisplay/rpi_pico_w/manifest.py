# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# The rpi_pico_w board package: what mip.install("rpi_pico_w") brings.
metadata(
    description="board_peripherals for a Raspberry Pi Pico W, on MicroPython",
    version="0.1.0",
)

require("omnipython")
require("boarddev")
require("battery_adc")

module("board_peripherals.py")
