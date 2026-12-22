# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# The esp32-p4-wifi6-dev-kit_pi-7in-dsi board package: what mip.install("esp32-p4-wifi6-dev-kit_pi-7in-dsi") brings.
metadata(
    description="Waveshare ESP32-P4-WIFI6-DEV-KIT with a 7\" Raspberry Pi DSI display (800x480) - MicroPython",
    version="0.5",
)

require("omnipython", version=">=0.8.3.dev4")  # displaydev with backlight=
require("audiodev")
require("boarddev")
require("displaydev")
require("ft6x36")
require("es8311")
require("camera_sensors")
require("imx219")
require("keypad_gpio")

module("board_config.py")
module("board_peripherals.py")
