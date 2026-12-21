# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Sleep until a timer runs out or a button is pressed, and say which.

The program light-sleeps until the time alarm or the pin alarm fires and
prints which one woke it. Then it deep-sleeps with the same two alarms. A
deep sleep restarts the program, so after that wake it prints what woke it
and stops. It uses CircuitPython's alarm API, so the same code runs on both.

Needs: an ESP32 board with a button wired between WAKE_PIN and ground. The
pin must be one that can wake deep sleep, and needs no resistor: the
program turns on the pin's own pull-up. On MicroPython, copy alarm.py and
boarddev.py onto the board; CircuitPython has alarm built in.

Run it:
    mpremote run alarm_simpletest.py
    Native USB drops while the board sleeps and comes back after a light
    sleep, but the computer has to open the port again, so read the output
    from a UART or a log file.

Tested on: LilyGO T-Watch S3, MicroPython 1.30.0-preview, with WAKE_PIN = 17
(the clock chip's interrupt line, pulled low by a countdown). Left alone, it
ended the light sleep and the deep sleep both with "timer" after 10 s. With
the line pulled low after about 5 s, both ended with "button". Not run on
CircuitPython.
"""

import alarm
import boarddev
import time

# Change these to match your setup.
WAKE_PIN = 0  # GPIO number of the button.
SLEEP_SECONDS = 10  # How long each sleep lasts if nobody presses it.



def name(woke):
    """Say which alarm fired."""
    return "timer" if isinstance(woke, alarm.time.TimeAlarm) else "button"


# After a deep sleep the program starts over: report the wake and stop.
if alarm.wake_alarm is not None:
    print("Deep sleep ended by:", name(alarm.wake_alarm))
    raise SystemExit

# Wake on a time, counted from now, or on the button pulling the pin low.
timer = alarm.time.TimeAlarm(epoch_time=int(time.time()) + SLEEP_SECONDS)
button = alarm.pin.PinAlarm(boarddev.pin(WAKE_PIN), value=False, pull=True)

# Light sleep keeps the program's place. It returns the alarm that fired.
print("Light sleeping for up to", SLEEP_SECONDS, "s")
print("Light sleep ended by:", name(alarm.light_sleep_until_alarms(timer, button)))

# Deep sleep restarts the program, so nothing after this call runs.
timer = alarm.time.TimeAlarm(epoch_time=int(time.time()) + SLEEP_SECONDS)
print("Deep sleeping for up to", SLEEP_SECONDS, "s")
alarm.exit_and_deep_sleep_until_alarms(timer, button)
