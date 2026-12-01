# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Draw on a display you see and use in a web browser.

RemoteDisplay is a display with no panel behind it: the board serves it as
a web page. This draws three boxes on it, and the display prints its
page's address. Then the example prints each click and key the browser
sends, for a minute.

Needs: a board on Wi-Fi, or CPython or desktop MicroPython on a computer,
with OmniPython's displaydev and multimer. On a board, set PORT to 80.

Run it:

    python remotedisplay_simpletest.py          # on a computer
    mpremote run remotedisplay_simpletest.py    # on a board

Then open the address it prints in a browser.

Tested on: CPython 3.12 on Linux and the MicroPython unix port, with the
page open in Chromium.

Also on stock firmware: MicroPython 1.29.0 on an Ai-Thinker
ESP32-Audio-Kit, and CircuitPython 10.3.2 on an Adafruit Qualia ESP32-S3.

Also on OmniPython 0.8.2.dev9: micropython on Linux and micropython.exe on
Windows 11, and its MicroPython firmware on a Waveshare ESP32-P4-WIFI6-DEV-
KIT.
"""

import time

import multimer
from displaydev import color565
from displaydev.remotedisplay import RemoteDisplay

# Change these to match your setup.
WIDTH, HEIGHT = 320, 240
PORT = 8080  # the page's TCP port
SECONDS = 60

# Make the display, and draw a background and three boxes on it.
display = RemoteDisplay(WIDTH, HEIGHT, port=PORT)
display.fill(color565(0, 0, 64))
display.fill_rect(20, 20, 80, 80, color565(255, 0, 0))
display.fill_rect(120, 20, 80, 80, color565(0, 255, 0))
display.fill_rect(220, 20, 80, 80, color565(0, 0, 255))
print("Click or type in the page; watching for %d seconds." % SECONDS)

# Print what the browser sends: clicks, drags and keys. Wait with
# multimer rather than time.sleep(): on CircuitPython the page is served
# only while multimer waits.
end = time.time() + SECONDS
while time.time() < end:
    for event in display.get_events():
        print(event)
    multimer.sleep_ms(50)
display.deinit()
