# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Find boards nearby over ESP-NOW, and say hello to each.

Run this on two or more ESP32 boards. Each one finds the others by a short
radio beacon that carries its name, chooses every board it hears, sends
them a hello every few seconds, and prints what they send back. No access
point is needed.

Needs: two or more ESP32 boards running MicroPython with espnow, and
OmniPython's endpointkit and espnowpeers. Boards joined to Wi-Fi must be
on the same access point, so the radios share a channel.

Run it:

    mpremote run espnowpeers_simpletest.py   # on each board

Tested on: two Seeed XIAO ESP32-C5 boards on OmniPython firmware
v1.30.0-preview.322, joined to the same access point: each found the
other and printed its hellos.
"""

import time

import endpointkit
from endpointkit.providers import espnow as espnowpeers

# Change these to match your setup.
SECONDS = 30  # how long to run
HELLO_MS = 3000  # time between hellos

espnowpeers.register()
endpointkit.refresh("espnow.peer")
start = last_hello = time.ticks_ms()
while time.ticks_diff(time.ticks_ms(), start) < SECONDS * 1000:
    # Find boards and read messages, then choose every board heard.
    endpointkit.poll()
    found = [endpoint.id for endpoint in endpointkit.endpoints("espnow.peer")]
    if found != [endpoint.id for endpoint in endpointkit.selected("espnow.peer")]:
        endpointkit.select("espnow.peer", found)
        print("Boards:", ", ".join(found))

    # Say hello now and then, and print what arrives.
    if time.ticks_diff(time.ticks_ms(), last_hello) >= HELLO_MS:
        espnowpeers.send(b"hello")
        last_hello = time.ticks_ms()
    message = espnowpeers.recv()
    if message is not None:
        print("From %s: %s" % message)
    time.sleep_ms(50)
