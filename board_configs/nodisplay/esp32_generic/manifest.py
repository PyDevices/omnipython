# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# The esp32_generic board package: what mip.install("esp32_generic") brings.
metadata(
    description="board_peripherals for a generic ESP32 board, on MicroPython",
    version="0.1.0",
)

require("omnipython")
require("boarddev")
require("keypad_gpio")

module("board_peripherals.py")
