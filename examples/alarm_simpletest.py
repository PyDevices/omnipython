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
program turns on the pin's own pull-up. On MicroPython, copy alarm.py onto the
board; CircuitPython has alarm built in. boarddev.pin() comes with the firmware
release that carries alarm; on older firmware, use machine.Pin(WAKE_PIN) instead.

Run it: save it on the board as main.py on MicroPython or as code.py on
CircuitPython, then reset the board. The program reports a deep-sleep wake
only if it starts at boot, so running it from a REPL shows the light sleep
and nothing after it. On MicroPython the board's native USB drops while it
sleeps and comes back after a light sleep, but the computer has to open the
port again, so read the output from a UART or a log file. On CircuitPython
a light sleep keeps USB up. A deep sleep with the cable in only pretends
unless boot.py turns USB off.

Tested on: LilyGO T-Watch S3 with WAKE_PIN = 17 (the clock chip's interrupt
line, pulled low by a countdown). On MicroPython 1.30.0-preview, left alone,
the light sleep and the deep sleep both ended with "timer" after 10 s; with
the line pulled low after about 5 s, both ended with "button". On
CircuitPython 11.0.0, run from the REPL, the light sleep ended with "timer"
after 10 s, and with "button" when the line was pulled low after 5 s.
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
