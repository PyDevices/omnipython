# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# The t-hmi board package: what mip.install("t-hmi") brings.
metadata(
    description="LILYGO T-HMI 320x240 (landscape) ST7789 I80 + XPT2046 (displayif native esp-lcd i80bus)",
    version="0.2",
)

require("omnipython")
require("boarddev")
require("displaydev")
require("st7789")
require("xpt2046")

module("board_config.py")
module("board_peripherals.py")
