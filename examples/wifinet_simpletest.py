# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""List the Wi-Fi networks in range as endpointkit endpoints.

Registers wifinet's provider, asks it for a scan, and prints each network
it found with its state: the one the board is on is connected, and the
rest are available. A picker (applibs.app's, say) shows the same list, and
choosing a network there joins it, as endpointkit.pair does here.

Needs: a board with Wi-Fi and OmniPython's endpointkit and wifinet.

Run it:

    mpremote run wifinet_simpletest.py

Tested on: Waveshare ESP32-S31-Touch-LCD-4.3C on OmniPython firmware
v1.30.0-preview.322, listing the networks in range.

Also on OmniPython 0.8.2.dev9: its MicroPython firmware on a Waveshare
ESP32-P4-WIFI6-DEV-KIT.
"""

import endpointkit
from endpointkit.providers import wifi as wifinet

# Register the provider and scan. The scan holds the board for a second or
# two, so it runs from poll, never on its own.
wifinet.register()
endpointkit.refresh("net")
endpointkit.poll()

# Print what it found, and which network is chosen.
for endpoint in endpointkit.endpoints("net"):
    print("%-40s %s" % (endpoint.label, endpoint.state))
print("Chosen:", endpointkit.selected("net"))

# To join one, pass its password once; it's remembered after that:
# endpointkit.pair("wifi:Cafe", "espresso")
