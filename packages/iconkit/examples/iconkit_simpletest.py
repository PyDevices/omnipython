# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Print a Material Design icon from iconkit as text.

Counts the icons iconkit ships at each size, then takes one icon's 8-bit
alpha mask and prints it with one character per pixel, darker characters
for more ink. The mask is what iconkit.gfx and iconkit.lvicons draw on a
display, and it costs no RAM. Success is a house drawn in characters.

Needs: iconkit, on a board or on a computer. No display.

Run it:

    mpremote run iconkit_simpletest.py

Tested on: CPython 3.12 on Linux and the MicroPython unix port
v1.30.0-preview.322.

Also on OmniPython 0.8.2.dev9: micropython and circuitpython on Linux,
micropython.exe and circuitpython.exe on Windows 11, and its MicroPython
firmware on a Waveshare ESP32-P4-WIFI6-DEV-KIT. And on OmniPython's
CircuitPython 11 beta firmware on the same board.
"""

import iconkit

# Change these to match your setup.
NAME = "home"  # any name iconkit.names() lists
SIZE = 24  # 24, or 48 for the app-tile icons

# See how many icons each size holds.
for size in (24, 48):
    print("%d icons at %d px" % (len(iconkit.names(size)), size))

# Print the icon's mask row by row.
mask, width, height = iconkit.mask(NAME, SIZE)
for y in range(height):
    print("".join(" .:#"[a // 64] for a in mask[y * width : (y + 1) * width]))
