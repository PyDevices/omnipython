# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Sleep until a timer runs out or a button is pressed, and say which.

The program light-sleeps until the time alarm or the pin alarm fires and
prints which one woke it. Then it deep-sleeps with the same two alarms. A
deep sleep restarts the program, so after that wake it prints what woke it
and stops. It uses CircuitPython's alarm API, so the same code runs on both.

Needs: an ESP32 board with a button wired to WAKE_PIN, which must be a pin
that can wake deep sleep. A button pulls the pin low when pressed, and the
pin needs a pull-up resistor to stay high between presses. On
MicroPython, copy alarm.py and boarddev.py onto the board; CircuitPython
has alarm built in.

Run it:
    mpremote run alarm_simpletest.py
    Native USB drops while the board sleeps, so watch the output on a UART.

Tested on: nothing yet.
"""

import alarm
import boarddev
import time

# Change these to match your setup.
WAKE_PIN = 0  # GPIO number of the button.
SLEEP_SECONDS = 10  # How long each sleep lasts if nobody presses it.

# After a deep sleep the program starts over: report the wake and stop.
if alarm.wake_alarm is not None:
    print("Deep sleep ended by:", alarm.wake_alarm)
    raise SystemExit

# Wake on a time, counted from now, or on the button pulling the pin low.
timer = alarm.time.TimeAlarm(epoch_time=int(time.time()) + SLEEP_SECONDS)
button = alarm.pin.PinAlarm(boarddev.pin(WAKE_PIN), value=False)

# Light sleep keeps the program's place. It returns the alarm that fired.
print("Light sleeping for up to", SLEEP_SECONDS, "s")
woke = alarm.light_sleep_until_alarms(timer, button)
print("Light sleep ended by:", "timer" if isinstance(woke, alarm.time.TimeAlarm) else "button")

# Deep sleep restarts the program, so nothing after this call runs.
timer = alarm.time.TimeAlarm(epoch_time=int(time.time()) + SLEEP_SECONDS)
print("Deep sleeping for up to", SLEEP_SECONDS, "s")
alarm.exit_and_deep_sleep_until_alarms(timer, button)
