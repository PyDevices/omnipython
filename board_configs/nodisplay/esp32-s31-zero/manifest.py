# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# The esp32-s31-zero board package: what mip.install("esp32-s31-zero") brings.
metadata(
    description="board_peripherals for the Waveshare ESP32-S31-Zero, on MicroPython",
    version="0.1.0",
)

require("omnipython")
require("boarddev")

module("board_peripherals.py")
