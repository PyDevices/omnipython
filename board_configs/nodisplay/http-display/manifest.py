# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# The http-display board package: what mip.install("http-display") brings.
# It has no board_peripherals: each board's own package brings that.
metadata(
    description="board_config for any board with no display: an HttpDisplay in a web browser, on MicroPython",
    version="0.1.1",
)

require("omnipython")
require("boarddev")
require("displaydev", version=">=0.11.0")  # HttpDisplay on httpserver

module("board_config.py")
