# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Form a Thread network, or join one, as an endpointkit endpoint.

With DATASET empty, the board forms a new Thread network and leads it,
and prints the network's dataset as hex. Put that hex in DATASET on a
second board and run it there: it joins the same network. Either way it
prints the board's Thread networks and its role, once it has one.

Needs: a board whose firmware has the openthread module (an ESP32-S31
built with ``--modules all,openthread``), with OmniPython's endpointkit
and threadnet.

Run it:

    mpremote run threadnet_simpletest.py

Tested on: an ESP32-S31 board on OmniPython 0.10.0rc1, forming a network
and leading it. Joining another board's network hasn't been run on hardware.
"""

import time

import endpointkit
from endpointkit.providers import thread as threadnet

# Change these to match your setup.
NAME = "example"  # the new network's name
CHANNEL = 25  # 11 to 26; 25 and 26 stay clear of Wi-Fi channels 1, 6, 11
DATASET = ""  # another board's dataset as hex, to join its network

threadnet.register()
if DATASET:
    # Scan until the network in the dataset appears, then join it.
    network = "thread:" + threadnet.extpanid(DATASET)
    endpointkit.refresh("thread.net")
    for _ in range(20):
        endpointkit.poll()
        if endpointkit.find(network) is not None:
            break
        time.sleep_ms(250)
    else:
        raise RuntimeError("Thread network not found. Is the first board still on it?")
    endpointkit.pair(network, DATASET)
    endpointkit.select("thread.net", network)
else:
    # Form a new network, and print what other boards need to join it.
    print("Dataset:", threadnet.form(NAME, CHANNEL))

# Watch the board take its place on the network, printing each change.
shown = None
for _ in range(20):
    time.sleep(1)
    endpointkit.poll()
    now = ["%s: %s, %s" % (ep.label, ep.state, ep.caps["role"]) for ep in endpointkit.endpoints("thread.net")]
    if now != shown:
        print("; ".join(now))
        shown = now
