# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""List paired phones that can share their network over Bluetooth.

Pair a phone with the board first. Its Bluetooth address appears
in the list without starting a tethering connection.

Needs: a Pico W or Pico 2 W running MicroPython with btclassic,
and endpointkit.

Run it:

    mpremote run bt_simpletest.py

Tested on: Unix MicroPython 1.30.0-preview.395, Unix CircuitPython 11.0.0
and CPython 3.12.3 (board requirement message only).
"""

import endpointkit

# Register the board's tethering provider.
try:
    from endpointkit.providers import bt

    bt.register()
except (ImportError, OSError) as error:
    print("Needs a Pico W or Pico 2 W running MicroPython with btclassic.", error)
else:
    found = endpointkit.endpoints("net")
    print("Found", len(found))
    for endpoint in found:
        print(endpoint.id, endpoint.label)
