# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# The adafruit_matrixportal_s3 board package: what mip.install("adafruit_matrixportal_s3") brings.
metadata(
    description="board_peripherals for an Adafruit MatrixPortal S3 with no matrix, on MicroPython",
    version="0.1.0",
)

require("omnipython")
require("boarddev")
require("keypad_gpio")
require("lis3dh")

module("board_peripherals.py")
