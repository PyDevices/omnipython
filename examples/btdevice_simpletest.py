# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""List the Bluetooth input devices the board can act as.

The list shows keyboard, mouse and gamepad outputs. The board
waits for you to choose one before connecting to a host.

Needs: a MicroPython board such as a Pico W with btclassic.HIDDevice,
and endpointkit.

Run it:

    mpremote run btdevice_simpletest.py

Tested on: MicroPython 1.30.0-preview.395 on the
Waveshare ESP32-S31-Touch-LCD-4.3C.
"""

import endpointkit

# Register the board's Bluetooth providers.
try:
    from endpointkit.providers import btdevice

    btdevice.register()
except (ImportError, OSError) as error:
    print("Needs a MicroPython board such as a Pico W with btclassic.HIDDevice.", error)
else:
    for kind in ("keys.out", "pointer.out", "gamepad.out"):
        found = endpointkit.endpoints(kind)
        print(kind, len(found))
        for endpoint in found:
            print(endpoint.label, endpoint.state)
