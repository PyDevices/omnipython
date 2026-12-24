# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Start Home from the install page's route and leave it cleanly.

Run by the workflow's macOS check, from the folder the page installs into
(~/.micropython), with SDL's dummy video and audio drivers. It starts Home the
way `import applibs.app; applibs.app.run()` does, prints "Home main loop
running" once the main loop has fired a timer, and after two seconds asks Home
to quit. The caller checks that line, the exit code and that "Home exited
cleanly" follows.
"""
import multimer, applibs.app
from appdev import lvgl

ticks = 0

def tick(_t):
    global ticks
    ticks += 1
    if ticks == 1:
        print("Home main loop running")
    if ticks == 4:
        lvgl.start().request_quit()

multimer.every(500, tick, name="route-check")
applibs.app.run()
print("Home exited cleanly")
