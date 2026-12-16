# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""List the vendor and product IDs on a board's USB host port.

Plug in a USB device. Each line shows a pair of four-digit hex IDs,
one for the vendor and one for the product.

Needs: an ESP32-S3 or ESP32-P4 running MicroPython with OmniPython's USB
host and usb-core. Use a separate UART or WebREPL for the console.

Run it:

    mpremote run usb_core_simpletest.py

Tested on: Unix MicroPython 1.30.0-preview.395, Unix CircuitPython 11.0.0
and CPython 3.12.3 (board requirement message only).
"""

import time

# Check for the board's host controller before starting the port.
try:
    import usb.core
except ImportError:
    available = False
else:
    available = hasattr(usb.core, "stats") and usb.core.stats() is not None

if not available:
    print("Needs an ESP32-S3 or ESP32-P4 with USB host firmware.")
else:
    # Wait for enumeration before listing every device on the port.
    time.sleep(1)
    devices = list(usb.core.find(find_all=True))
    print("USB devices:", len(devices))
    for device in devices:
        print("%04x:%04x" % (device.idVendor, device.idProduct))
