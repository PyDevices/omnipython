# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Freeze wifi_manager into your firmware."""

metadata(
    description="Join Wi-Fi and configure saved networks.",
    version="0.9.1rc7",
)

require("boarddev")
require("multimer")

# The optional LVGL setup screen uses appdev and lvgl.

module("wifi.py", base_path="../../lib")
module("wifi_manager.py", base_path="../../lib")
