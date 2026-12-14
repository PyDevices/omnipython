# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Freeze appdev into your firmware."""

metadata(
    description="Portable app loops, input and LVGL integration.",
    version="0.0.0",
)

require("boarddev")
require("multimer")
require("omnipython-core")

# HID endpoint integration uses endpointkit if installed. The LVGL adapter needs lvgl.

package("appdev", base_path="../../lib")
