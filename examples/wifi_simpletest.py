# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""List the Wi-Fi networks in range, then join yours.

The program scans and prints each network's name, signal strength and
channel, strongest first. Then it joins the network named in settings.toml
and prints the address the board was given. It uses CircuitPython's
wifi.radio API, so the same code runs on both.

Needs: a board with Wi-Fi, and a settings.toml on it that holds
CIRCUITPY_WIFI_SSID and CIRCUITPY_WIFI_PASSWORD, read through OmniPython's
boarddev, so copy boarddev.py onto the board, on stock CircuitPython too. On
MicroPython, copy wifi.py as well; CircuitPython has wifi built in.

Run it:
    mpremote run wifi_simpletest.py

Tested on: an ESP32-S3 board on MicroPython 1.30 preview.

Also on OmniPython 0.8.2.dev9: its MicroPython firmware on a Waveshare
ESP32-P4-WIFI6-DEV-KIT.

Also on a Waveshare ESP32-S3-Touch-LCD-4.3, on MicroPython 1.30.0-preview
and on CircuitPython 11.0.0.
"""

import wifi

from boarddev import env_get

# Read the network from settings.toml.
WIFI_SSID = env_get("CIRCUITPY_WIFI_SSID")
WIFI_PASSWORD = env_get("CIRCUITPY_WIFI_PASSWORD")

# List every network in range, strongest first.
print("Networks in range:")
for network in wifi.radio.start_scanning_networks():
    print("  %-32s %4d dBm  channel %d" % (network.ssid, network.rssi, network.channel))
wifi.radio.stop_scanning_networks()

# Join yours. This raises ConnectionError on a wrong password or a
# network that isn't in range.
print("Joining", WIFI_SSID)
wifi.radio.connect(WIFI_SSID, WIFI_PASSWORD)

# Say where the board is on the network.
print("Address:", wifi.radio.ipv4_address)
print("Signal: ", wifi.radio.ap_info.rssi, "dBm")
