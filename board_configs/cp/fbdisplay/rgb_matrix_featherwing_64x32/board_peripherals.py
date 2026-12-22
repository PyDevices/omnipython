# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""board_peripherals for the Adafruit Feather ESP32-S3 with the RGB Matrix
FeatherWing, on CircuitPython.

``battery`` reads the Feather's fuel gauge. Depending on the board's revision
that is a MAX17048 at I2C address 0x36 or an LC709203F at 0x0B, so the role
looks at which one answers and uses Adafruit's library for it. It is not
proved on hardware yet.
"""

import sys

import boarddev

PERIPHERALS = frozenset({"battery"})

_MAX17048 = 0x36
_LC709203F = 0x0B

_power = None


def load_peripherals(ns):
    boarddev.bind_lazy(ns, sys.modules[__name__])


class _Gauge:
    """What a ``battery`` role gives apps: ``percent`` (0 to 100), ``voltage``
    (volts at the cell) and ``charging``. Adafruit's gauges call the first two
    ``cell_percent`` and ``cell_voltage``."""

    def __init__(self, chip):
        self._chip = chip

    @property
    def percent(self):
        return self._chip.cell_percent

    @property
    def voltage(self):
        return self._chip.cell_voltage

    @property
    def charging(self):
        # Only the MAX17048 reports a charge rate (percent per hour).
        rate = getattr(self._chip, "charge_rate", None)
        return rate is not None and rate > 0


def battery():
    """The Feather's fuel gauge on the STEMMA QT I2C bus, a MAX17048 or an
    LC709203F, whichever answers.

    Raises ``RuntimeError`` naming the addresses that did answer when neither
    chip does. Not yet proved on hardware."""
    global _power
    import board
    import digitalio
    import time

    # The STEMMA QT connector, its pullups and the gauge sit behind I2C_POWER.
    if _power is None:
        _power = digitalio.DigitalInOut(board.I2C_POWER)
        _power.switch_to_output(value=True)
        time.sleep(0.1)
    i2c = board.I2C()
    while not i2c.try_lock():
        pass
    try:
        found = i2c.scan()
    finally:
        i2c.unlock()
    if _MAX17048 in found:
        from adafruit_max1704x import MAX17048

        return _Gauge(MAX17048(i2c))
    if _LC709203F in found:
        from adafruit_lc709203f import LC709203F

        return _Gauge(LC709203F(i2c))
    raise RuntimeError(
        "no fuel gauge: neither the MAX17048 (0x36) nor the LC709203F (0x0b) answered; I2C saw %s"
        % ([hex(a) for a in found] or "nothing")
    )
