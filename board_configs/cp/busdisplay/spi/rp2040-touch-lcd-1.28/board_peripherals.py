# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""board_peripherals for the Waveshare RP2040-Touch-LCD-1.28, on CircuitPython.

The same board as the MicroPython config in busdisplay/spi/rp2040-touch-lcd-1.28.
``accelerometer`` and ``gyroscope`` are one QMI8658 on the IMU I2C bus (SCL
GP7, SDA GP6), which the touch controller shares; ``battery`` reads VSYS
through the divider on GP29.

Importing this file never starts the display. When ``board_config`` is
imported it takes its I2C bus from here, so touch and the IMU share one bus
object.
"""

import sys

import board
import boarddev

PERIPHERALS = frozenset({"accelerometer", "gyroscope", "battery"})

_i2c = None
_imu = None


def load_peripherals(ns):
    boarddev.bind_lazy(ns, sys.modules[__name__])


class _I2CMem:
    """machine.I2C's register calls over a busio.I2C, for the QMI8658 driver
    written for MicroPython."""

    def __init__(self, bus):
        self._bus = bus

    def _lock(self):
        while not self._bus.try_lock():
            pass

    def writeto_mem(self, addr, reg, buf):
        self._lock()
        try:
            self._bus.writeto(addr, bytes([reg]) + bytes(buf))
        finally:
            self._bus.unlock()

    def readfrom_mem(self, addr, reg, n):
        buf = bytearray(n)
        self._lock()
        try:
            self._bus.writeto_then_readfrom(addr, bytes([reg]), buf)
        finally:
            self._bus.unlock()
        return buf


def _bus():
    """The IMU I2C bus (SCL GP7, SDA GP6) at 100 kHz: the QMI8658 and touch."""
    global _i2c
    if _i2c is None:
        import busio

        _i2c = busio.I2C(board.IMU_SCL, board.IMU_SDA, frequency=100_000)
    return _i2c


def _qmi8658():
    global _imu
    if _imu is None:
        from qmi8658 import QMI8658

        _imu = QMI8658(_I2CMem(_bus()))
    return _imu


def accelerometer():
    """The QMI8658: ``acceleration`` is (x, y, z) in g."""
    return _qmi8658()


def gyroscope():
    """The same QMI8658 as ``accelerometer``: ``gyro`` is (x, y, z) in degrees per second."""
    return _qmi8658()


def battery():
    """VSYS through a 200k/100k divider on GP29: ``voltage`` is VSYS, in volts.

    VSYS is the battery voltage less the power-path drop, or about 5 V on USB.
    """
    from battery_adc import BatteryADC

    return BatteryADC(board.BAT_ADC, scale=3.0)
