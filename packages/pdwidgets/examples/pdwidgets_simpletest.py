# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Count button presses with a pdwidgets button and label.

Builds a screen with a title, a button and a label, and adds one to the
count on the label each time you tap or click the button. The app keeps
running after the script ends, as every pdwidgets app does.

Needs: a board_config with a display_drv and touch, which an OmniPython
board package or omnipython-desktop provides, with appdev and pdwidgets.

Run it:

    python examples/pdwidgets_simpletest.py   # from the pdwidgets folder

Tested on: CPython 3.12 on Linux and the MicroPython unix port, using a
browser display for the board config and pressing its widgets from a browser.

Also on stock firmware: MicroPython 1.29.0 on an Ai-Thinker
ESP32-Audio-Kit, and CircuitPython 10.3.2 on an Adafruit Qualia ESP32-S3.

Also on OmniPython 0.8.2.dev9: micropython and circuitpython on Linux,
micropython.exe and circuitpython.exe on Windows 11, and its MicroPython
firmware on a Waveshare ESP32-P4-WIFI6-DEV-KIT.
"""

import appdev
import board_config
import pdwidgets as pd

# Make the app and a screen on the board's display.
app = appdev.App(board_config)
display = pd.Display(board_config.display_drv, app, 40)
screen = pd.Screen(display, visible=False)

# Put a title at the top, and a button in the middle.
pd.Label(screen.top, value="pdwidgets")
button = pd.Button(screen.main, w=160, h=60, align=pd.ALIGN.CENTER, label="Press me")
# The label gets a background, so each new count covers the old one.
count = pd.Label(screen.main, value="Pressed 0 times", align=pd.ALIGN.BOTTOM, bg=screen.main.bg)
presses = 0


def pressed(_sender, _event):
    """Add one to the count and show it."""
    global presses
    presses += 1
    count.value = "Pressed %d times" % presses


# Count each press, and show the screen.
button.add_event_cb(pd.events.MOUSEBUTTONDOWN, pressed)
screen.visible = True
