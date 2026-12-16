# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Show a greeting on the active LVGL screen.

Start the LVGL display and input loop from board_config. A centered
label appears for two seconds before the app closes.

Needs: OmniPython with LVGL and a display in board_config.

Run it:

    python appdev_lvgl_simpletest.py

Tested on: Unix MicroPython 1.30.0-preview.395, Unix CircuitPython 11.0.0
and CPython 3.12.3.
"""

import lvgl as lv

import multimer
from appdev import lvgl

# Connect LVGL to the display before creating any widgets.
app = lvgl.start()
label = lv.label(lv.screen_active())
label.set_text("Hello, LVGL!")
label.center()
print(label.get_text())

# Let the event loop draw the label and shut down the display.
multimer.after(2000, lambda timer: app.request_quit())
app.run()
