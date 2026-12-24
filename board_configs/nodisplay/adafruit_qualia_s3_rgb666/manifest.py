# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# The adafruit_qualia_s3_rgb666 board package: what mip.install("adafruit_qualia_s3_rgb666") brings.
metadata(
    description="board_peripherals for the Adafruit Qualia ESP32-S3 RGB666 with no panel, on MicroPython",
    version="0.1.0",
)

require("omnipython")
require("boarddev")
require("keypad_gpio")
require("pca9554")

module("board_peripherals.py")
