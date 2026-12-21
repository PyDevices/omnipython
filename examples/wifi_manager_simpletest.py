# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Join a known Wi-Fi network, and choose whether the radio may sleep.

Joins the strongest network the board knows, from settings.toml or an earlier
join, and prints its address and the networks it remembers. Then it
applies POWER_SAVE: power saving lets the radio sleep between the access
point's beacons, which saves battery but makes every reply to the board
wait. By default it's off on a board with no battery, and on with one.

Needs: a board with Wi-Fi and OmniPython's wifi_manager, with a settings.toml
that holds CIRCUITPY_WIFI_SSID and CIRCUITPY_WIFI_PASSWORD, or a network it
joined before.

Run it:

    mpremote run wifi_manager_simpletest.py

Tested on: Waveshare ESP32-S31-Touch-LCD-4.3C on OmniPython firmware
v1.30.0-preview.322: it joined, and turned power saving on.

Also on stock firmware: MicroPython 1.29.0 on an Ai-Thinker
ESP32-Audio-Kit, and CircuitPython 10.3.2 on an Adafruit Qualia ESP32-S3.

Also on OmniPython 0.8.2.dev9: its MicroPython firmware on a Waveshare
ESP32-P4-WIFI6-DEV-KIT.
"""

import wifi_manager

# Change these to match your setup.
POWER_SAVE = None  # True, False, or None for the board's default

# Join a network, or start setup mode on the screen if none is in range.
address = wifi_manager.connect()
print("Joined, address", address)
print("Remembered networks:", ", ".join(wifi_manager.networks()))

# Choose power saving. The choice is remembered across boots.
if POWER_SAVE is not None:
    wifi_manager.set_power_save(POWER_SAVE)
print("Power saving is", "on" if wifi_manager.power_save() else "off")
