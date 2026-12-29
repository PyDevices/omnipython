# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# The seeed_xiao_esp32s3 board package: what mip.install("seeed_xiao_esp32s3") brings.
metadata(
    description="board_peripherals for the Seeed Studio XIAO ESP32S3, on MicroPython",
    version="0.1.0",
)

require("omnipython")
require("boarddev")
require("bledev")
require("keypad_gpio")

module("board_peripherals.py")
