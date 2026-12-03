# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Read an XPT2046 resistive touch controller on CircuitPython.

The same reads, calibration and ``read_point`` as the MicroPython driver
(``drivers/touch/xpt2046.py``), over a ``busio.SPI`` and ``digitalio`` pins.
``spi`` is a ``busio.SPI``; ``cs`` and ``int_pin`` are pins (``board.X`` or
``microcontroller.pin.GPIOn``).
"""

import digitalio


def _besttwoavg(x, y, z):
    da = x - y if x > y else y - x
    db = x - z if x > z else z - x
    dc = z - y if z > y else y - z
    if da <= db and da <= dc:
        return (x + y) >> 1
    if db <= da and db <= dc:
        return (x + z) >> 1
    return (y + z) >> 1


_Z_THRESHOLD = 25
_CMD_X = 0x90
_CMD_Y = 0xD0
_CMD_Z1 = 0xB0
_CMD_Z2 = 0xC0


class Touch:
    """Serial interface for XPT2046 Touch Screen Controller."""

    def __init__(self, spi, cs, int_pin=None, baudrate=2_000_000):
        self.spi = spi
        self.baudrate = baudrate
        self.cs = digitalio.DigitalInOut(cs)
        self.cs.switch_to_output(value=True)
        self.int_pin = None
        if int_pin is not None:
            self.int_pin = digitalio.DigitalInOut(int_pin)
            self.int_pin.switch_to_input(pull=digitalio.Pull.UP)
        self.cal = False
        self.tx16 = bytearray(2)
        self.rx16 = bytearray(2)

    def calibrate(self, xmin, xmax, ymin, ymax, width, height, orientation):
        self.xmin = xmin
        self.xmax = xmax
        self.ymin = ymin
        self.ymax = ymax
        self.orientation = orientation
        if orientation % 2 == 0:
            self.width = height
            self.height = width
        else:
            self.width = width
            self.height = height
        self.cal = True

    def _transfer16(self, value):
        self.tx16[0] = (value >> 8) & 0xFF
        self.tx16[1] = value & 0xFF
        self.spi.write_readinto(self.tx16, self.rx16)
        return (self.rx16[0] << 8) | self.rx16[1]

    def _sample(self):
        """CS-held conversion: z, xraw, yraw (LilyGO's ``pressed`` sequence)."""
        while not self.spi.try_lock():
            pass
        try:
            self.spi.configure(baudrate=self.baudrate, polarity=0, phase=0)
            self.cs.value = False
            z1 = self._transfer16(_CMD_Z1) >> 4
            z2 = self._transfer16(_CMD_Z2) >> 4
            x0 = self._transfer16(_CMD_X) >> 4
            y0 = self._transfer16(_CMD_Y) >> 4
            x1 = self._transfer16(_CMD_X) >> 4
            y1 = self._transfer16(_CMD_Y) >> 4
            x2 = self._transfer16(_CMD_X) >> 4
            y2 = self._transfer16(_CMD_Y) >> 4
            self._transfer16(0)
            self.cs.value = True
        finally:
            self.spi.unlock()
        return abs(z1) - abs(z2), _besttwoavg(x0, x1, x2), _besttwoavg(y0, y1, y2)

    def raw_touch(self):
        _z, x, y = self._sample()
        return x, y

    def _map(self, v, vmin, vmax, maxv):
        if vmax == vmin:
            return 0
        return int((v - vmin) / (vmax - vmin) * maxv)

    def _map_raw(self, xraw, yraw, clip=False):
        x = self._map(xraw, self.xmin, self.xmax, self.width)
        y = self._map(yraw, self.ymin, self.ymax, self.height)
        if clip:
            x = max(0, min(x, self.width - 1))
            y = max(0, min(y, self.height - 1))
        if self.orientation % 2 == 1:
            return y, self.width - x
        return x, y

    def read_point(self, clip=True):
        """One sample: None when up, else ``(x, y)``."""
        irq = self.int_pin is not None and not self.int_pin.value
        z, xraw, yraw = self._sample()
        if not irq and abs(z) < _Z_THRESHOLD:
            return None
        if not self.cal:
            return 0, 0
        return self._map_raw(xraw, yraw, clip=clip)

    def read_points(self, clip=True):
        """Contacts as ``((x, y),)``, or ``()`` when up."""
        point = self.read_point(clip=clip)
        return (point,) if point is not None else ()
