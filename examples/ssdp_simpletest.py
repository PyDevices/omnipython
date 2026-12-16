# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""List what's on the network, and show up in Windows' Network folder.

Asks the network what's there with SSDP, the way routers, TVs and printers
are found, and prints each answer. Then it advertises itself under NAME for
15 seconds: Windows' File Explorer lists it under Network, and a double click
opens URL.

Needs: MicroPython on an ESP32 or a Pico W board on Wi-Fi, or CPython on a
computer (from WSL, Windows' firewall drops the answers, so use Windows'
own Python), with OmniPython's ssdp and multimer. CircuitPython with
socketpool and Wi-Fi supports discovery only.

Run it:

    python ssdp_simpletest.py
    mpremote run ssdp_simpletest.py

Tested on: Waveshare ESP32-S31-Touch-LCD-4.3C on OmniPython firmware
v1.30.0-preview.322, found from Windows' Python under its name, and CPython
3.14 on Windows 11 for the search.

Also on stock firmware: MicroPython 1.29.0 on an Ai-Thinker
ESP32-Audio-Kit.

Also on OmniPython 0.8.2.dev9: its MicroPython firmware on a Waveshare
ESP32-P4-WIFI6-DEV-KIT.
"""

import sys

import multimer
from omnipython import ssdp

# Change these to match your setup.
NAME = "OmniPython example"  # the name the Network folder shows
URL = "https://omnipython.org/"  # the page a double click opens
PORT = 8080  # HTTP port for the device description
SECONDS = 15  # how long to stay listed

# Ask what's on the network and print each device that answers, once.
seen = set()
try:
    devices = ssdp.search(seconds=3)
except ImportError as error:
    print("Discovery needs sockets.", error)
    devices = []
for found in devices:
    if found["host"] not in seen:
        seen.add(found["host"])
        name = found.get(ssdp.NAME_HEADER.lower()) or found.get("server", "")
        print("%-15s %s" % (found["host"], name))

# CircuitPython can search but cannot join the multicast group to advertise.
if sys.implementation.name != "circuitpython":
    from omnipython import webserver

    # Start the shared server before SSDP adds its description page.
    webserver.start(port=PORT)
    entry = ssdp.advertise(NAME, url=URL)
    try:
        print("Listed as %r for %d seconds" % (NAME, SECONDS))
        print(entry.location())
        multimer.sleep_ms(SECONDS * 1000)
    finally:
        entry.withdraw()
    print("Withdrawn")
