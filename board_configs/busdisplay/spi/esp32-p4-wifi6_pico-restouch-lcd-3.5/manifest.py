# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# The esp32-p4-wifi6_pico-restouch-lcd-3.5 board package: what
# mip.install("esp32-p4-wifi6_pico-restouch-lcd-3.5") brings.
metadata(
    description="Waveshare ESP32-P4-WIFI6 (Pico size) with a Pico-ResTouch-LCD-3.5 (MicroPython)",
    version="0.1.0",
)

require("omnipython")
require("audiodev")
require("boarddev")
require("displaydev")
require("ili9488_restouch")
require("es8311")
require("xpt2046")
require("camera_sensors")
require("imx219")

module("board_config.py")
module("board_peripherals.py")
module("restouch_touch.py")
