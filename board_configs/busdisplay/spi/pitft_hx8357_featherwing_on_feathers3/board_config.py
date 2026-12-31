# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Adafruit 3.5" TFT FeatherWing (HX8357D) + STMPE610 on an Unexpected Maker FeatherS3

The HX8357D takes the ILI9341 driver's init unchanged; only the size differs:
320x480 native, shown as 480x320 landscape. Pins are the FeatherS3's GPIO
numbers for the wing's Feather pins: TFT CS D9 (GPIO1), DC D10 (GPIO3),
touch CS D6 (GPIO38), SPI on GPIO36/35/37. The panel's reset is wired to the
Feather's own reset, so the bus has none.
"""

from ili9341 import ILI9341
from machine import SPI, Pin
from spibus import SPIBus
from stmpe610 import STMPE610


_SCK, _MOSI, _MISO = 36, 35, 37
_TOUCH_CS = 38  # D6
_shared_dma = hasattr(SPIBus, "device")
_dma_kw = dict(dma=32768, swap_bytes=True) if _shared_dma else {}
display_bus = SPIBus(
    id=1,
    baudrate=24_000_000,
    sck=_SCK,
    mosi=_MOSI,
    miso=_MISO,
    command=3,  # D10
    chip_select=1,  # D9
    **_dma_kw,
)

# The 3.5" wing's panel runs along the chip's y with the screen at rotation 90,
# which is the driver's rotation 0 mapping; y is reversed in the calibration.
_CALIBRATION = ((143, 3_964), (3_919, 354))


def _make_touch(spi, cs):
    return STMPE610(
        spi, cs=cs, width=480, height=320, rotation=0,
        calibration=_CALIBRATION,
    )


try:
    if _shared_dma:
        # Configure the hardware touch CS before sending any display commands.
        touch_spi = display_bus.device(_TOUCH_CS, baudrate=1_000_000, phase=1)
        touch = _make_touch(touch_spi, None)

    display_drv = ILI9341(
        display_bus,
        width=320,
        height=480,
        colstart=0,
        rowstart=0,
        rotation=90,
        mirrored=False,
        color_depth=16,
        bgr=True,
        reverse_bytes_in_word=not _shared_dma,
    )
    if not _shared_dma:
        touch_spi = SPI(
            1,
            baudrate=1_000_000,
            sck=Pin(_SCK),
            mosi=Pin(_MOSI),
            miso=Pin(_MISO),
        )
        touch = _make_touch(touch_spi, _TOUCH_CS)
except Exception:
    display_bus.deinit()
    raise


def _touch_points():
    if not touch.touched:
        return ()
    point = touch.touch_point
    if point is None:
        return ()
    return (tuple(point),)


touch_rotation_table = (0, 0, 0, 0)

touch_read = _touch_points

from board_peripherals import PERIPHERALS, load_peripherals

load_peripherals(globals())
