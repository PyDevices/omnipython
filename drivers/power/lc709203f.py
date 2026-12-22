# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Read a battery through the onsemi LC709203F fuel gauge.

Runs on MicroPython and CircuitPython: pass a ``machine.I2C`` or a
``busio.I2C``, and the pack's capacity in mAh::

    gauge = LC709203F(i2c, pack_mah=1000)
    gauge.voltage, gauge.percent

The register map, the CRC and the setup sequence follow Adafruit's
``adafruit_lc709203f`` library, checked against the LC709203F datasheet.
Setup puts the chip in operating mode, sets its pack size (the APA register)
and the 4.2 V battery profile, and restarts its state-of-charge estimate.

The chip can't tell charging from discharging, so there is no ``charging``.
Below 2.5 V no battery is fitted, the usual protection cutoff of a LiPo cell.
A charger that holds the pin near 4.2 V with no cell still reads as a
battery: voltage alone can't tell.
"""

import time

_ADDR = 0x0B
_INIT_RSOC = 0x07
_CELL_VOLTAGE = 0x09  # mV
_APA = 0x0B
_RSOC = 0x0D  # percent
_BATTERY_PROFILE = 0x12
_POWER_MODE = 0x15

_OPERATE = 0x0001
_PROFILE_4V2 = 1
_RESTART_ESTIMATE = 0xAA55

# Pack capacity in mAh to the chip's APA value: Adafruit's table.
_APA_FOR_MAH = {
    100: 0x08,
    200: 0x0B,
    400: 0x0E,
    500: 0x10,
    1000: 0x19,
    2000: 0x2D,
    2200: 0x30,
    3000: 0x36,
}

_NO_CELL_BELOW = 2.5


def _crc8(data):
    """CRC-8, polynomial 0x07, start 0, over the bytes of ``data``."""
    crc = 0
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = ((crc << 1) ^ 0x07) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
    return crc


class LC709203F:
    """LC709203F fuel gauge on an I2C bus.

    Args:
        i2c: a ``machine.I2C`` or ``busio.I2C``.
        pack_mah: the battery's capacity: 100, 200, 400, 500, 1000, 2000,
            2200 or 3000. The chip has only these steps, so pick the nearest.
        address: the gauge's I2C address.

    Raises ``ValueError`` for a ``pack_mah`` the chip has no step for, and
    ``OSError`` when a reply's CRC is wrong or the chip doesn't answer its
    wake-up write after three tries.
    """

    def __init__(self, i2c, pack_mah=500, address=_ADDR):
        if pack_mah not in _APA_FOR_MAH:
            raise ValueError("pack_mah must be one of %s" % sorted(_APA_FOR_MAH))
        self._i2c = i2c
        self._addr = address
        self._busio = hasattr(i2c, "try_lock")
        self._reg = bytearray(1)
        self._buf = bytearray(3)
        # The chip can NACK while it sleeps, so the wake-up write gets three
        # tries, as in Adafruit's library.
        for attempt in range(3):
            try:
                self._write(_POWER_MODE, _OPERATE)
                break
            except OSError:
                if attempt == 2:
                    raise
                time.sleep(0.1)
        self._write(_APA, _APA_FOR_MAH[pack_mah])
        self._write(_BATTERY_PROFILE, _PROFILE_4V2)
        time.sleep(0.1)
        self._write(_INIT_RSOC, _RESTART_ESTIMATE)
        time.sleep(0.1)

    def _write(self, reg, value):
        # The CRC covers the write address, the register and the two data bytes.
        lo = value & 0xFF
        hi = value >> 8
        frame = bytes((reg, lo, hi, _crc8((self._addr << 1, reg, lo, hi))))
        if self._busio:
            while not self._i2c.try_lock():
                pass
            try:
                self._i2c.writeto(self._addr, frame)
            finally:
                self._i2c.unlock()
        else:
            self._i2c.writeto_mem(self._addr, reg, frame[1:])

    def _read(self, reg):
        """A register as an unsigned 16-bit number; raises on a bad CRC."""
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
        lo, hi, crc = self._buf
        # The CRC covers the write address, the register, the read address
        # and the two data bytes.
        if crc != _crc8((self._addr << 1, reg, (self._addr << 1) | 1, lo, hi)):
            raise OSError("LC709203F: CRC mismatch reading register 0x%02x" % reg)
        return (hi << 8) | lo

    @property
    def voltage(self):
        """Battery voltage in volts, or None with no battery."""
        volts = self._read(_CELL_VOLTAGE) / 1000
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
        return max(0, min(100, self._read(_RSOC)))
