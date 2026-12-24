# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Show a board's Ethernet port as an endpointkit endpoint.

Registers ethnet's provider beside wifinet's and prints the network
endpoints: the Ethernet port, with its address once it has a link and a
lease, and the Wi-Fi networks. Set USE_ETHERNET to True to move the
board's traffic onto Ethernet; Wi-Fi stays up beside it.

Needs: a board with an Ethernet port that its board_config sets up (the
Waveshare ESP32-P4-WIFI6-DEV-KIT, say), on OmniPython's ESP32 firmware,
with endpointkit, ethnet and wifinet. Plug in a cable to see an address.

Run it:

    mpremote run ethnet_simpletest.py

Tested on: Waveshare ESP32-P4-WIFI6-DEV-KIT on OmniPython 0.10.0rc45
(MicroPython 1.30 preview), cabled to a PC sharing its connection. With
USE_ETHERNET = True, Ethernet had a DHCP address within the 5-second wait
and was chosen.
"""

import time

import endpointkit
from endpointkit.providers import eth as ethnet
from endpointkit.providers import wifi as wifinet

# Change these to match your setup.
USE_ETHERNET = False  # True moves the board's traffic onto Ethernet

# Register both uplinks. Ethernet turns on when it's chosen, so turn the
# port on here to see whether it has a link.
wifinet.register()
provider = ethnet.register()
provider.nic.active(True)
time.sleep(5)  # wait for a link and a DHCP lease
endpointkit.refresh("net")

# Move traffic onto Ethernet if asked.
if USE_ETHERNET:
    endpointkit.select("net", "eth:0")

# Print each network endpoint, and which one carries traffic.
for endpoint in endpointkit.endpoints("net"):
    print("%-40s %s" % (endpoint.label, endpoint.state))
print("Chosen:", endpointkit.selected("net"))
