# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""List what's on the network, and show up in Windows' Network folder.

Asks the network what's there with SSDP, the way routers, TVs and printers
are found, and prints each answer. Then it advertises itself under NAME for
a minute: Windows' File Explorer lists it under Network, and a double click
opens URL.

Needs: MicroPython on an ESP32 or a Pico W board on Wi-Fi, or CPython on a
computer (from WSL, Windows' firewall drops the answers, so use Windows'
own Python), with OmniPython's ssdp and multimer.

Run it:

    mpremote run ssdp_simpletest.py

Tested on: Waveshare ESP32-S31-Touch-LCD-4.3C on OmniPython firmware
v1.30.0-preview.322, found from Windows' Python under its name, and CPython
3.14 on Windows 11 for the search.

Also on stock firmware: MicroPython 1.29.0 on an Ai-Thinker
ESP32-Audio-Kit.

Also on OmniPython 0.8.2.dev9: its MicroPython firmware on a Waveshare
ESP32-P4-WIFI6-DEV-KIT.
"""

import time

from omnipython import ssdp

# Change these to match your setup.
NAME = "OmniPython example"  # the name the Network folder shows
URL = "https://omnipython.org/"  # the page a double click opens
SECONDS = 60  # how long to stay listed

# Ask what's on the network and print each device that answers, once.
seen = set()
for found in ssdp.search(seconds=3):
    if found["host"] not in seen:
        seen.add(found["host"])
        name = found.get(ssdp.NAME_HEADER.lower()) or found.get("server", "")
        print("%-15s %s" % (found["host"], name))

# Advertise, wait, then leave the list at once.
entry = ssdp.advertise(NAME, url=URL)
print("Listed as %r for %d seconds" % (NAME, SECONDS))
time.sleep(SECONDS)
entry.withdraw()
print("Withdrawn")
