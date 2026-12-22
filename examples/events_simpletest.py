# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Make events, tell them apart by type, and add one of your own.

Every input in OmniPython, from a touch screen to a USB keyboard, arrives
as one of these small named tuples. A program looks at .type and reads the
fields it needs. Here three events are made by hand, the way a display
backend makes them, and handled in a loop.

Needs: nothing but inputevents, so no board or display.

Run it:
    micropython events_simpletest.py

Tested on: the unix ports of MicroPython and CircuitPython, and CPython
3.12 on Linux and 3.14 on Windows.

Also on stock firmware: MicroPython 1.29.0 on an Ai-Thinker
ESP32-Audio-Kit, and CircuitPython 10.3.2 on an Adafruit Qualia ESP32-S3.

Also on OmniPython 0.8.2.dev9: micropython and circuitpython on Linux,
micropython.exe and circuitpython.exe on Windows 11, and its MicroPython
firmware on a Waveshare ESP32-P4-WIFI6-DEV-KIT. And on OmniPython's
CircuitPython 11 beta firmware on the same board.
"""

import inputevents

# Add an event type of your own, with its own fields.
inputevents.register_event("ALARM", fields="type minutes")

# A press and a release of the left mouse button, and the alarm.
queue = [
    inputevents.Button(inputevents.MOUSEBUTTONDOWN, (120, 80), 1, False, None),
    inputevents.Button(inputevents.MOUSEBUTTONUP, (122, 81), 1, False, None),
    inputevents.Alarm(inputevents.ALARM, 5),
]

# Handle each one by its type.
for event in queue:
    if event.type == inputevents.MOUSEBUTTONDOWN:
        print("Button %d pressed at %s" % (event.button, event.pos))
    elif event.type == inputevents.MOUSEBUTTONUP:
        print("Button %d released at %s" % (event.button, event.pos))
    elif event.type == inputevents.ALARM:
        print("Alarm after %d minutes" % event.minutes)
