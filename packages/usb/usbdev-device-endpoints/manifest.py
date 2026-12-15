# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

metadata(
    description="What this board can offer a USB host, as endpointkit endpoints: a keyboard, mouse or gamepad, shared files or a drive, a network adapter, a webcam, or a sound card (speaker, microphone or headset).",
    version="0.0.0",
)

require("usb-device")
require("endpointkit")
require("multimer")
package("usbdev")
