# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

metadata(
    description="Board peripherals for the Waveshare ESP32-P4-ETH on MicroPython",
    version="0.1.0",
)

require("omnipython")
require("audiodev")
require("boarddev")
require("es8311")
require("camera_sensors")
require("imx219")

module("board_peripherals.py")
