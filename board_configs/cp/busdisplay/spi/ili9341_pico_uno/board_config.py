# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Pico + ILI9341 Arduino shield — CircuitPython

For a Pico-sized board in a Pico-to-Uno adapter, such as the Waveshare
RP2040-Plus, whose CircuitPython build names only GP pins and has no
board.SPI() or board.I2C(). The pins are the MicroPython config's.
"""

from adafruit_focaltouch import Adafruit_FocalTouch
import board
import busio
from displayio import release_displays
from fourwire import FourWire
from ili9341 import ILI9341


release_displays()

# A module name keeps the SPI object alive: FourWire alone doesn't, and the
# panel stops answering once the collector frees it.
spi = busio.SPI(board.GP18, MOSI=board.GP19, MISO=board.GP16)
display_bus = FourWire(
    spi,
    command=board.GP3,
    chip_select=board.GP17,
    baudrate=62_500_000,
)

display_drv = ILI9341(
    display_bus,
    width=240,
    height=320,
    colstart=0,
    rowstart=0,
    rotation=0,
    mirrored=False,
    color_depth=16,
    bgr=True,
    reverse_bytes_in_word=True,
    invert=False,
)
i2c = busio.I2C(board.GP21, board.GP20, frequency=100_000)
touch = Adafruit_FocalTouch(i2c)


def _touch_points():
    touches = touch.touches
    if not touches:
        return ()
    return tuple((t["x"], t["y"], 0, t["id"]) for t in touches)


touch_rotation_table = (6, 3, 0, 5)

touch_read = _touch_points
touch_fingers = 2  # fingers the panel reports at once, each with its id
