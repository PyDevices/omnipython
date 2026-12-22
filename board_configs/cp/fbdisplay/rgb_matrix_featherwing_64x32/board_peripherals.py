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


# The MAX17048 datasheet's operating range starts at 2.5 V, and 2.5 V is the
# usual protection cutoff of a LiPo cell. A reading below it means no cell is
# fitted. Not proved on hardware.
_NO_CELL_BELOW = 2.5


class _Gauge:
    """What a ``battery`` role gives apps: ``voltage`` (volts at the cell) and
    ``percent`` (0 to 100), both None when the cell voltage is below what a
    LiPo can hold, so no battery is fitted. A charger that holds the BAT pin
    near 4.2 V with no cell fitted still reads as a battery: this check can't
    see that. Adafruit's gauges call these ``cell_voltage`` and
    ``cell_percent``."""

    def __init__(self, chip):
        self._chip = chip

    @property
    def voltage(self):
        volts = self._chip.cell_voltage
        return volts if volts >= _NO_CELL_BELOW else None

    @property
    def percent(self):
        if self.voltage is None:
            return None
        return max(0, min(100, self._chip.cell_percent))


class _MaxGauge(_Gauge):
    """The MAX17048 also reports a charge rate (percent per hour)."""

    @property
    def charging(self):
        return self._chip.charge_rate > 0


def battery():
    """The Feather's fuel gauge on the STEMMA QT I2C bus, a MAX17048 or an
    LC709203F, whichever answers.

    Raises ``RuntimeError`` naming the addresses that did answer when neither
    chip does. The LC709203F gauge has no ``charging``, as it can't tell.
    Not yet proved on hardware.

    Adafruit's guide to the LC709203F battery monitor
    (https://learn.adafruit.com/adafruit-esp32-s3-feather/battery-monitor-lc709203f)
    says a fault in CircuitPython's I2C on the ESP32-S3 leaves the LC709203F
    unreadable. Boards made from about February 2023 have the MAX17048 and
    aren't affected; on an older board the gauge may not read here. The
    MicroPython config's driver doesn't use CircuitPython's I2C."""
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

        return _MaxGauge(MAX17048(i2c))
    if _LC709203F in found:
        from adafruit_lc709203f import LC709203F

        return _Gauge(LC709203F(i2c))
    raise RuntimeError(
        "no fuel gauge: neither the MAX17048 (0x36) nor the LC709203F (0x0b) answered; I2C saw %s"
        % ([hex(a) for a in found] or "nothing")
    )
