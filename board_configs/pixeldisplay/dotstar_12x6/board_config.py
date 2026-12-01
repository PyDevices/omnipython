# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""DotStar 12x6 grid — MicroPython DotStar grid"""

import dotstar
from machine import Pin, SoftSPI

from displaydev.pixeldisplay import PixelDisplay, PixelFramebuffer

pixel_width = 12
pixel_height = 6

# The grid's clock and data go on D13 and D11, as in the CircuitPython config.
# Those aren't a hardware SPI pair on most boards, so the bus is SoftSPI, which
# takes a MISO pin too: D12 is configured as an input and never read.
_spi = SoftSPI(baudrate=4_000_000, sck=Pin(13), mosi=Pin(11), miso=Pin(12))
pixels = dotstar.DotStar(_spi, pixel_width * pixel_height, brightness=0.3, auto_write=False)

_pixel_framebuf = PixelFramebuffer(pixels, pixel_width, pixel_height, alternating=False)
display_drv = PixelDisplay(_pixel_framebuf)
