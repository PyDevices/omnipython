# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Freeze displaydev into your firmware."""

metadata(
    description="Display drivers and display and input endpoints.",
    version="0.0.0",
)

require("boarddev")
require("endpointkit")
require("multimer")
require("omnipython-core")
require("omnipython-web", version=">=0.11.0")

# Host backends ship in omnipython-desktop. Local hardware comes from your board config.

package(
    "displaydev",
    files=(
        "__init__.py",
        "_domkeys.py",
        "_remotefast.py",
        "_remotepage.py",
        "auto.py",
        "busdisplay.py",
        "endpoints.py",
        "fbdisplay.py",
        "pixeldisplay.py",
        "remotedisplay.py",
    ),
    base_path="../../lib",
)
