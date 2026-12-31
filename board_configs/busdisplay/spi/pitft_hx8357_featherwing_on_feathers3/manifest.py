# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# The pitft_hx8357_featherwing_on_feathers3 board package: what mip.install("pitft_hx8357_featherwing_on_feathers3") brings.
metadata(
    description="Adafruit 3.5\" TFT FeatherWing (HX8357D) + STMPE610 on an Unexpected Maker FeatherS3",
    version="0.2",
)

require("omnipython")
require("boarddev")
require("displaydev")
require("ili9341")
require("stmpe610")
require("battery_adc")
require("sdcard")  # micropython-lib's: frozen into OmniPython firmware, or mip.install("sdcard") first

module("board_config.py")
module("board_peripherals.py")
