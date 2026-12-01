# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Advertise a web service on the local network, then look for others.

Announces a service of type ``_http._tcp`` under the name in
``INSTANCE_NAME``, the way a board with a web page would, then asks the
network for every ``_http._tcp`` service and prints what answers. On a
computer, the service this program advertises is in the list too; a
board doesn't answer its own question.

Needs: a network. On a computer, CPython with omnipython-desktop, which
brings python-zeroconf. On a board, OmniPython firmware,
which has mdns built in, already connected to Wi-Fi.

Run it:

    python mdns_simpletest.py

Tested on: CPython 3.12 on Linux (WSL) and CPython 3.14 on Windows 11, and
a Seeed XIAO ESP32-C5 on OmniPython firmware v1.30.0-preview.322, which
found a service a Windows computer advertised.

Also on OmniPython 0.8.2.dev9: its MicroPython firmware on a Waveshare
ESP32-P4-WIFI6-DEV-KIT.
"""

import mdns

# Change these to match your setup.
INSTANCE_NAME = "OmniPython example"
PORT = 8080
SEARCH_SECONDS = 3

# On a board, use the Wi-Fi interface. On a computer, use None.
try:
    import network

    interface = network.WLAN(network.STA_IF)
except (ImportError, AttributeError):
    interface = None

# Start mDNS and advertise the service.
server = mdns.Server(interface)
server.instance_name = INSTANCE_NAME
server.advertise_service(service_type="_http", protocol="_tcp", port=PORT, txt_records=["path=/"])
print("Advertising %r as %s.local, port %d" % (INSTANCE_NAME, server.hostname, PORT))

# Ask the network for every web service, and print each answer.
print("Looking for _http._tcp services for %d seconds..." % SEARCH_SECONDS)
for service in server.find(service_type="_http", protocol="_tcp", timeout=SEARCH_SECONDS):
    print("  %s at %s (%s), port %d" % (service.instance_name, service.hostname, service.ipv4_address, service.port))

# Withdraw the service before the program ends.
server.deinit()
