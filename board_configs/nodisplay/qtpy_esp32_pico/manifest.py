# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# The qtpy_esp32_pico board package: what mip.install("qtpy_esp32_pico") brings.
metadata(
    description="board_peripherals for a bare Adafruit QT Py ESP32 Pico, on MicroPython",
    version="0.1.0",
)

require("omnipython")
require("boarddev")
require("keypad_gpio")

module("board_peripherals.py")
