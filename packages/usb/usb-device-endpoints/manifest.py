# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

metadata(
    description="What this board can be to a computer over USB, as endpointkit endpoints: a keyboard, mouse or gamepad, shared files or a drive, a network adapter, a webcam.",
    version="0.1.0",
)

require("usb-device")
require("endpointkit")
package("usb")
