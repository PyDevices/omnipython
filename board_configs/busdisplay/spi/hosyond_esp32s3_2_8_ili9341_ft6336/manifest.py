# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# The hosyond_esp32s3_2_8_ili9341_ft6336 board package: what mip.install("hosyond_esp32s3_2_8_ili9341_ft6336") brings.
metadata(
    description="Hosyond ESP32-S3 2.8 inch 240x320 ILI9341 capacitive touch display",
    version="0.1",
)

require("omnipython")
require("boarddev")
require("audiodev")
require("displaydev")
require("ili9341")
require("ft6x36")
require("battery_adc")
require("es8311")

module("board_config.py")
module("board_peripherals.py")
