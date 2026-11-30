# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Show which network your computer is on, as an endpointkit endpoint.

Registers hostnet's provider, which reports the link the operating system
routes through, with this computer's address, and lists the other network
interfaces. It only reports: the operating system picks the network, so
choosing another interface here is refused.

Needs: CPython with omnipython-desktop. Desktop MicroPython can't read
its own address, so it lists the network as unavailable.

Run it:

    python hostnet_simpletest.py

Tested on: CPython 3.12 on Linux (WSL) and CPython 3.14 on Windows 11.
"""

import endpointkit
import hostnet

# List the network endpoints, and which one is chosen.
hostnet.register()
for endpoint in endpointkit.endpoints("net"):
    print(endpoint.id, endpoint.label, endpoint.state)
print("Chosen:", endpointkit.selected("net"))

