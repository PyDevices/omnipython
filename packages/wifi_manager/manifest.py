# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Freeze wifi_manager into your firmware."""

metadata(
    description="Join Wi-Fi and configure saved networks.",
    version="0.0.0",
)

require("boarddev")
require("multimer")
require("omnipython-web", version=">=0.11.0")

# The optional LVGL setup screen uses appdev and lvgl.

module("wifi.py", base_path="../../lib")
module("wifi_manager.py", base_path="../../lib")
