# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Read the ResTouch's XPT2046 on the display's own SPI pins.

The touch controller shares SCK and MOSI with the display, whose bus owns
them, and answers on the P4's I2C clock. `TouchSPI` borrows the two pins for
each transfer, bit-bangs it, and gives them back, so the display keeps its
DMA bus and the I2C bus keeps its pin.
"""

from machine import Pin, mem32
from micropython import const

# ESP32-P4 GPIO matrix and IO MUX registers.
_ENABLE_W1TS = const(0x500E0024)
_OUT_SEL = const(0x500E0558)  # pin 0's output source; 4 bytes per pin
_IO_MUX = const(0x500E1004)  # pin 0's pad settings; 4 bytes per pin
_FROM_GPIO = const(256)  # the output source that is the GPIO's own latch
_INPUT_ENABLE = const(1 << 9)


class TouchSPI:
    """The `write_readinto` of an SPI bus, bit-banged on borrowed pins.

    Args:
        sck: The display bus's clock pin number.
        mosi: The display bus's data pin number.
        miso: The pin number the touch controller answers on. Its direction
            is left alone, so an I2C bus on it keeps working.
    """

    def __init__(self, sck, mosi, miso):
        self._sck_sel = _OUT_SEL + 4 * sck
        self._mosi_sel = _OUT_SEL + 4 * mosi
        self._enable = (1 << sck) | (1 << mosi)
        # No mode: constructing the pins leaves them as the bus set them.
        self._sck = Pin(sck)
        self._mosi = Pin(mosi)
        self._miso = Pin(miso)
        mem32[_IO_MUX + 4 * miso] |= _INPUT_ENABLE

    def write_readinto(self, out, into):
        """Clock ``out`` out in SPI mode 0, reading as many bytes into ``into``."""
        sck, mosi, miso = self._sck, self._mosi, self._miso
        sck_was = mem32[self._sck_sel]
        mosi_was = mem32[self._mosi_sel]
        sck(0)
        mem32[_ENABLE_W1TS] = self._enable
        mem32[self._sck_sel] = _FROM_GPIO
        mem32[self._mosi_sel] = _FROM_GPIO
        for i, byte in enumerate(out):
            value = 0
            for shift in range(7, -1, -1):
                mosi((byte >> shift) & 1)
                sck(1)
                value = (value << 1) | miso()
                sck(0)
            into[i] = value
        mem32[self._sck_sel] = sck_was
        mem32[self._mosi_sel] = mosi_was
