# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Read a battery through the Analog Devices (Maxim) MAX17048 fuel gauge.

Runs on MicroPython and CircuitPython: pass a ``machine.I2C`` or a
``busio.I2C``::

    gauge = MAX17048(i2c)
    gauge.voltage, gauge.percent, gauge.charging

The gauge needs no setup: it models the cell from its voltage alone, so
``percent`` settles over the first minutes after the cell is fitted. The
register layout is from the MAX17048 datasheet, checked against Adafruit's
``adafruit_max1704x`` library.

Below 2.5 V, the bottom of the MAX17048's operating range and the usual
protection cutoff of a LiPo cell, no battery is fitted. A charger that holds
the pin near 4.2 V with no cell still reads as a battery: voltage alone can't
tell.
"""

import struct

_ADDR = 0x36
_VCELL = 0x02  # 78.125 uV per bit
_SOC = 0x04  # high byte whole percent, low byte 1/256 percent
_VERSION = 0x08  # 0x001x
_CRATE = 0x16  # signed, 0.208 percent per hour per bit

_NO_CELL_BELOW = 2.5


class MAX17048:
    """MAX17048 fuel gauge on an I2C bus.

    Args:
        i2c: a ``machine.I2C`` or ``busio.I2C``.
        address: the gauge's I2C address.

    Raises ``OSError`` when the chip at ``address`` isn't a MAX1704x.
    """

    def __init__(self, i2c, address=_ADDR):
        self._i2c = i2c
        self._addr = address
        self._busio = hasattr(i2c, "try_lock")
        self._reg = bytearray(1)
        self._buf = bytearray(2)
        version = self._word(_VERSION)
        if version & 0xFFF0 != 0x0010:
            raise OSError("MAX17048: version register reads 0x%04x, not 0x001x" % version)

    def _word(self, reg):
        """A big-endian register, as an unsigned 16-bit number."""
        if self._busio:
            self._reg[0] = reg
            while not self._i2c.try_lock():
                pass
            try:
                self._i2c.writeto_then_readfrom(self._addr, self._reg, self._buf)
            finally:
                self._i2c.unlock()
        else:
            self._i2c.readfrom_mem_into(self._addr, reg, self._buf)
        return (self._buf[0] << 8) | self._buf[1]

    @property
    def voltage(self):
        """Battery voltage in volts, or None with no battery."""
        volts = self._word(_VCELL) * 78.125e-6
        return volts if volts >= _NO_CELL_BELOW else None

    @property
    def present(self):
        """True when the cell voltage says a battery is connected."""
        return self.voltage is not None

    @property
    def percent(self):
        """State of charge from 0 to 100, or None with no battery."""
        if not self.present:
            return None
        return max(0, min(100, self._word(_SOC) / 256))

    @property
    def charging(self):
        """True while the gauge sees the cell's charge rising."""
        return self.present and self.charge_rate > 0

    @property
    def charge_rate(self):
        """Charge rate in percent per hour: positive while charging."""
        return struct.unpack(">h", struct.pack(">H", self._word(_CRATE)))[0] * 0.208
