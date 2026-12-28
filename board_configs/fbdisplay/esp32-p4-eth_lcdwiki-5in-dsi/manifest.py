# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# The esp32-p4-eth_lcdwiki-5in-dsi board package: what mip.install("esp32-p4-eth_lcdwiki-5in-dsi") brings.
metadata(
    description="Waveshare ESP32-P4-ETH with an lcdwiki 5\" 5-DSI-A DSI display (800x480) - MicroPython",
    version="0.1.0",
)

require("omnipython")
require("audiodev")
require("boarddev")
require("displaydev")
require("ft6x36")
require("es8311")
require("camera_sensors")
require("imx219")

module("board_config.py")
module("board_peripherals.py")
