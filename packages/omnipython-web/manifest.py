# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Freeze omnipython-web into your firmware."""

metadata(
    description="HTTP, WebSocket and SSDP services.",
    version="0.9.1rc7",
)

require("multimer")
require("omnipython-core")

# Board identity can use boarddev if installed. Network discovery can use the port radio.

package(
    "omnipython",
    files=("webserver.py", "ssdp.py"),
    base_path="../../lib",
)
