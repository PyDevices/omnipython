# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Freeze medialink into your firmware."""

metadata(
    description="Send and receive live audio and video.",
    version="0.9.1rc7",
)

require("boarddev")
require("endpointkit")
require("omnipython-web")
require("wifi_manager")

# Discovery can also use the port's mDNS backend or BLE from bledev.

package("medialink", base_path="../../lib")
