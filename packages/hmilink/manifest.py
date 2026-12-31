# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Freeze hmilink into your firmware."""

metadata(
    description="Link a control panel to a device.",
    version="0.0.0",
)

require("endpointkit")
require("omnipython-web", version=">=0.11.0")

# Install bledev to use the Bluetooth transport. mDNS is optional for TCP discovery.

package("hmilink", base_path="../../lib")
