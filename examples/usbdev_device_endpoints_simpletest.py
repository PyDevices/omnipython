# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""List the USB functions the board can offer a computer.

Each line shows an endpoint kind and the host it serves.
Listing the options leaves the current USB connection alone.

Needs: an ESP32-S3 or ESP32-P4 running MicroPython with USB device
support and usbdev-device-endpoints. Install usb_hid for keyboard output.

Run it:

    mpremote run usbdev_device_endpoints_simpletest.py

Tested on: Unix MicroPython 1.30.0-preview.395, Unix CircuitPython 11.0.0
and CPython 3.12.3 (board requirement message only).
"""

import endpointkit

# Register the USB device providers supported by this firmware.
try:
    from usbdev.device import endpoints

    providers = endpoints.register()
except (ImportError, OSError) as error:
    print("Needs an ESP32-S3 or ESP32-P4 with USB device support.", error)
else:
    count = 0
    for provider in providers:
        for endpoint in endpointkit.endpoints(provider.kind):
            print(provider.kind, endpoint.label)
            count += 1
    print("USB endpoints:", count)
