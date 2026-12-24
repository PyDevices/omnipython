# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# The um_feathers3 board package: what mip.install("um_feathers3") brings.
metadata(
    description="board_peripherals for an Unexpected Maker FeatherS3 with nothing fitted, on MicroPython",
    version="0.1.0",
)

require("omnipython")
require("boarddev")
require("keypad_gpio")
require("battery_adc")

module("board_peripherals.py")
