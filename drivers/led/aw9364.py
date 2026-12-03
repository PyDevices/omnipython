# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Set the brightness of an AW9364 LED driver, the backlight chip on LILYGO's T-Display-S3 and T-RGB.

The AW9364 has no PWM input. Its one control pin, EN, counts pulses: raising
EN turns the LEDs on at full current, and each short low pulse after that
steps the current down one of 16 levels, from level 1 back round to full.
Holding EN low for more than 2.5 ms turns it off and forgets the level.

A PWM on EN is read as a stream of those pulses, so the brightness it gives
depends on how many land between two reads, not on the duty. This driver
sends the count itself.

Example:
    ```python
    from aw9364 import AW9364
    from machine import Pin

    backlight = AW9364(Pin(38))
    backlight(0.5)  # half brightness: level 8 of 16
    ```

Pass one to a display driver as ``backlight=`` and the driver's `brightness`
sets it.
"""

import time

import machine

#: The number of brightness levels the chip has.
LEVELS = 16

_OFF_MS = 3  # EN low longer than 2.5 ms turns the chip off
_READY_US = 30  # EN high this long before the first step pulse (20 us minimum)


class AW9364:
    """An AW9364 on one output pin.

    The chip is turned off and back on at full when this is made, so the level
    it holds is known.

    Args:
        pin (machine.Pin): The pin wired to EN, made an output here.
    """

    def __init__(self, pin):
        self._pin = pin
        pin.init(machine.Pin.OUT, value=0)
        time.sleep_ms(_OFF_MS)
        self._level = 0
        self.level(LEVELS)

    def level(self, n):
        """Set the brightness to level *n*, 0 (off) to `LEVELS` (full)."""
        n = min(max(int(n), 0), LEVELS)
        pin = self._pin
        if n == 0:
            pin.value(0)
            time.sleep_ms(_OFF_MS)
            self._level = 0
            return
        if self._level == 0:
            pin.value(1)
            time.sleep_us(_READY_US)
            self._level = LEVELS
        # Each pulse steps one level down, wrapping from 1 back to full.
        pulses = (self._level - n) % LEVELS
        if pulses:
            # A low pulse stretched past 500 us by an interrupt could read as
            # the start of an off; with interrupts held each lasts a few us.
            state = machine.disable_irq()
            try:
                for _ in range(pulses):
                    pin.value(0)
                    pin.value(1)
            finally:
                machine.enable_irq(state)
        self._level = n

    def __call__(self, brightness):
        """Set the brightness from 0.0 (off) to 1.0 (full).

        Any level above 0 is at least the chip's lowest step.
        """
        n = round(brightness * LEVELS)
        if brightness > 0 and n == 0:
            n = 1
        self.level(n)
