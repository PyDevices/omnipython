# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Draw a greeting and the 16 ANSI colors on a terminal.

Look for a green greeting and a strip of colored blocks. On firmware
with os.dupterm the display also shows the REPL.

Needs: a 16-bit display in board_config, pygraphics, palettes' ANSI
palette and vtterm installed
(``mip.install("github:PyDevices/omnipython/packages/vtterm")``).
Nothing else may be drawing on the display, so run it instead of Home or an
LVGL app.

Run it:

    python vtterm_simpletest.py
    mpremote run vtterm_simpletest.py
    mpremote repl

Tested on: Waveshare ESP32-S3-Touch-LCD-4.3, OmniPython MP firmware.
Also on Unix MicroPython 1.30.0-preview.395, Unix CircuitPython 11.0.0
and CPython 3.12.3.
"""

import os

from board_config import display_drv
from vtterm import Terminal

# Change these to match your setup.
FONT_HEIGHT = 16  # 8, 14 or 16 pixels; the font is 8 pixels wide

# Fit a terminal to the whole display.
terminal = Terminal(display_drv, font_height=FONT_HEIGHT)
screen = terminal.screen

# Write a greeting in bold green, then the 16 colors as a strip of blocks.
terminal.write(b"\x1b[1;32mvtterm\x1b[0m: %d columns, %d rows\r\n" % (screen.cols, screen.rows))
for color in range(16):
    terminal.write(b"\x1b[48;5;%dm  " % color)
terminal.write(b"\x1b[0m\r\n")

# Only ports with os.dupterm can attach the REPL to the display.
if hasattr(os, "dupterm"):
    from vtterm.console import Console

    console = Console(terminal)
    console.attach()
    print("The REPL is on the display. Type 1+1 over USB.")
else:
    print("Drew 16 colors on a %d by %d terminal." % (screen.cols, screen.rows))
