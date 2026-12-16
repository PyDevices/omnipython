# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""List the serial ports on a board.

Each line shows a port's ID and name. UARTs come from the board
configuration and Bluetooth ports from the firmware.

Needs: a MicroPython or CircuitPython board with a configured UART or Bluetooth,
and endpointkit.

Run it:

    mpremote run boardserial_simpletest.py

Tested on: Unix MicroPython 1.30.0-preview.395, Unix CircuitPython 11.0.0
and CPython 3.12.3 (board requirement message only).
"""

import endpointkit

# Register the board's serial providers.
try:
    from endpointkit.providers import boardserial

    boardserial.register()
except (ImportError, OSError) as error:
    print("Needs a MicroPython or CircuitPython board with a configured UART or Bluetooth.", error)
else:
    found = endpointkit.endpoints("serial")
    print("Found", len(found))
    for endpoint in found:
        print(endpoint.id, endpoint.label)
