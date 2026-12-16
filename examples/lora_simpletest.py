# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Find the board's LoRa radio.

Look for lora:radio in the list. Reading the board configuration
leaves the radio off.

Needs: a MicroPython board with a LoRa radio in board_peripherals,
and endpointkit.

Run it:

    mpremote run lora_simpletest.py

Tested on: Unix MicroPython 1.30.0-preview.395, Unix CircuitPython 11.0.0
and CPython 3.12.3 (board requirement message only).
"""

import endpointkit

# Register the board's radio provider.
try:
    from endpointkit.providers import lora

    lora.register()
except (ImportError, OSError) as error:
    print("Needs a MicroPython board with a LoRa radio in board_peripherals.", error)
else:
    found = endpointkit.endpoints("lora.radio")
    print("Found", len(found))
    for endpoint in found:
        print(endpoint.id, endpoint.label)
