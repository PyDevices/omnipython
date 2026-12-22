# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# The t-display-s3 board package: what mip.install("t-display-s3") brings.
metadata(
    description="T-Display-S3 170x320 ST7789 display",
    version="0.5",
)

require("omnipython", version=">=0.8.3.dev4")  # displaydev with backlight=
require("boarddev")
require("displaydev")
require("st7789")
require("aw9364")
require("battery_adc")

module("board_config.py")
module("board_peripherals.py")
