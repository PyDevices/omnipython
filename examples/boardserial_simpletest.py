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

Tested on: MicroPython 1.30.0-preview.395 on the
Waveshare ESP32-S31-Touch-LCD-4.3C.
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
