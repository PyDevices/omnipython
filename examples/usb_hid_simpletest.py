# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Be a USB mouse that moves your computer's pointer around a square.

usb_hid is CircuitPython's module of the same name, on MicroPython. The
board shows up on your computer as a keyboard, a mouse and media keys,
and keeps its serial port, so the REPL stays on the same cable. Then it
moves the pointer right, down, left and up, and never clicks.

Needs: an ESP32-S2, S3 or P4 board running OmniPython firmware, with
``omip install usb_hid``. Plug the board's USB device port into your computer.

Run it:

    mpremote run usb_hid_simpletest.py

Tested on: LILYGO T-Display-S3 on OmniPython firmware v1.30.0-preview.322,
plugged into Windows 11: the pointer went round the square and back.
"""

import struct
import time

import usb_hid
from usb_hid import Device

# Change these to match your setup.
STEP = 10  # pixels the pointer moves each report, -127 to 127
STEPS = 20  # reports along each side of the square

# Present the keyboard, mouse and media keys. The board re-enumerates.
usb_hid.enable()
time.sleep_ms(2000)  # let the computer finish setting it up

# Move the pointer around a square. A mouse report is the buttons, then how
# far it moved in x and y, then the wheel.
for dx, dy in ((STEP, 0), (0, STEP), (-STEP, 0), (0, -STEP)):
    for _ in range(STEPS):
        Device.MOUSE.send_report(struct.pack("<Bbbb", 0, dx, dy, 0))
        time.sleep_ms(20)
print("Moved the pointer around a square")
