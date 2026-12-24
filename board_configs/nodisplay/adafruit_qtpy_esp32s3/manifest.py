# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# The adafruit_qtpy_esp32s3 board package: what mip.install("adafruit_qtpy_esp32s3") brings.
metadata(
    description="board_peripherals for a bare Adafruit QT Py ESP32-S3, on MicroPython",
    version="0.1.0",
)

require("omnipython")
require("boarddev")
require("keypad_gpio")

module("board_peripherals.py")
