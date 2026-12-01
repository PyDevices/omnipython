# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Print colours from three palettes, by number and by name.

Makes the Windows 16-colour palette, a colour wheel and a 3x3x3 colour
cube for a 16-bit display, and prints a few entries from each as RGB565
values with their names. Index a palette the same way to get the colour
for a fill, a label or a progress bar.

Needs: palettes, on a board or on a computer. No display.

Run it:

    mpremote run palettes_simpletest.py

Tested on: CPython 3.12 on Linux and the MicroPython unix port
v1.30.0-preview.322.

Also on stock firmware: MicroPython 1.29.0 on an Ai-Thinker
ESP32-Audio-Kit, and CircuitPython 10.3.2 on an Adafruit Qualia ESP32-S3.

Also on OmniPython 0.8.2.dev9: micropython and circuitpython on Linux,
micropython.exe and circuitpython.exe on Windows 11, and its MicroPython
firmware on a Waveshare ESP32-P4-WIFI6-DEV-KIT. And on OmniPython's
CircuitPython 11 beta firmware on the same board.
"""

from palettes import get_palette

# Change these to match your setup.
COLOR_DEPTH = 16  # 16 for RGB565 displays, 24 for RGB888
SWAPPED = False  # True if your display wants the two bytes swapped

# Make three palettes for the display. A tuple keeps them in order on
# every interpreter, where a dict might not.
palettes = (
    ("default", get_palette("default", color_depth=COLOR_DEPTH, swapped=SWAPPED)),
    ("wheel", get_palette("wheel", length=12, color_depth=COLOR_DEPTH, swapped=SWAPPED)),
    ("cube", get_palette("cube", size=3, color_depth=COLOR_DEPTH, swapped=SWAPPED)),
)

# Print the first four colours of each, with their names.
for name, palette in palettes:
    print("%s, %d colours:" % (name, len(palette)))
    for i in range(4):
        print("  %2d  0x%04X  %s" % (i, palette[i], palette.color_name(i)))
