# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""List USB peripherals by the role they play on the board.

Plug a keyboard into the host port. Look for its name under keys
after the board has had a moment to identify it.

Needs: an ESP32-S3 or ESP32-P4 running MicroPython with USB host
support and usbdev-host-endpoints. Use a separate UART or WebREPL.

Run it:

    mpremote run usbdev_host_endpoints_simpletest.py

Tested on: Unix MicroPython 1.30.0-preview.395, Unix CircuitPython 11.0.0
and CPython 3.12.3 (board requirement message only).
"""

import time

import endpointkit

# Register the USB host providers supported by this firmware.
try:
    from usbdev.host import endpoints

    providers = endpoints.register()
except (ImportError, OSError) as error:
    print("Needs an ESP32-S3 or ESP32-P4 with USB host support.", error)
else:
    # Give newly attached devices time to enumerate.
    time.sleep(1)
    endpointkit.poll()
    count = 0
    for provider in providers:
        for endpoint in endpointkit.endpoints(provider.kind):
            print(provider.kind, endpoint.label)
            count += 1
    print("USB endpoints:", count)
