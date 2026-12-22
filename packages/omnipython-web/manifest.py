# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Freeze omnipython-web into your firmware."""

metadata(
    description="SSDP discovery and device descriptions.",
    version="0.0.0",
)

require("multimer")
require("omnipython-core")

# A standalone SSDP install uses the server from omnipython to serve descriptions.
module("boardweb.py", base_path="../../lib")
package("omnipython", files=("ssdp.py",), base_path="../../lib")
