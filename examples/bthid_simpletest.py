# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Find nearby Bluetooth keyboards, mice and gamepads.

Put the input device in pairing mode. After the scan, look for its
name and pairing state in the list.

Needs: a MicroPython board such as a Pico W with btclassic.HIDHost,
and endpointkit.

Run it:

    mpremote run bthid_simpletest.py

Tested on: Unix MicroPython 1.30.0-preview.395, Unix CircuitPython 11.0.0
and CPython 3.12.3 (board requirement message only).
"""

import time

import endpointkit

# Register the board's Bluetooth providers.
try:
    from endpointkit.providers import bthid

    bthid.register()
except (ImportError, OSError) as error:
    print("Needs a MicroPython board such as a Pico W with btclassic.HIDHost.", error)
else:
    # One scan covers all three kinds of input.
    endpointkit.refresh("keys")
    for i in range(110):
        endpointkit.poll()
        time.sleep_ms(100)

    for kind in ("keys", "pointer", "gamepad"):
        found = endpointkit.endpoints(kind)
        print(kind, len(found))
        for endpoint in found:
            print(endpoint.label, endpoint.state)
