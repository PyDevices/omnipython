# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""LILYGO T-HMI 320x240 (landscape) ST7789 I80 + XPT2046 (displayif native esp-lcd i80bus)."""

from i80bus import I80Bus
from machine import SPI, Pin
from st7789 import ST7789
from xpt2046 import Touch


# LilyGO power rails (reed-switch / battery path).
Pin(14, Pin.OUT, value=1)  # PWR_ON
Pin(10, Pin.OUT, value=1)  # PWR_EN

display_bus = I80Bus(
    command=7,
    chip_select=6,
    write=8,
    data_pins=[48, 47, 39, 40, 41, 42, 45, 46],
    frequency=15_000_000,  # pixels go missing at the bus's 30 MHz default
)

display_drv = ST7789(
    display_bus,
    width=240,
    height=320,
    colstart=0,
    rowstart=0,
    # The panel is 240x320 portrait; the board comes up landscape, turned 90
    # degrees. Rotation 0 is MADCTL BGR (0x08), TFT_eSPI Setup207's rot0;
    # mirrored=False added MX (0x48) and looked mirrored.
    rotation=90,
    mirrored=True,
    color_depth=16,
    bgr=True,
    reverse_bytes_in_word=True,
    invert=False,
    brightness=1.0,
    backlight_pin=38,
    backlight_on_high=True,
    reset_pin=None,
    reset_high=True,
    power_pin=None,
    power_on_high=True,
)

# Resistive touch on a dedicated SPI bus (not the parallel LCD).
# Pins: LilyGO pins.h TOUCHSCREEN_*; SPI mode/baud match arduino_xpt2046.
touch_spi = SPI(
    1,
    baudrate=2_000_000,
    polarity=0,
    phase=0,
    sck=Pin(1),
    mosi=Pin(3),
    miso=Pin(4),
)
touch = Touch(
    spi=touch_spi,
    cs=Pin(2),
    int_pin=Pin(9),  # driver enables PULL_UP; IRQ active-low
)

# x from LilyGO examples/touch/touch.ino's default cal; y measured on targets
# across the screen, where LilyGO's (1877 to 311) put every tap about 35 px
# too high and ran out above the top tenth. xpt2046.calibrate(orientation=0) swaps
# width/height args into map size, so pass the panel's (height, width) to end up
# with its 240x320 portrait coordinates; the touch rotation table below turns
# them with the screen.
touch.calibrate(
    xmin=1788,
    xmax=285,
    ymin=1716,
    ymax=76,
    width=320,
    height=240,
    orientation=0,
)


# Resistive contacts drop out briefly; keep last point for a few polls so LVGL
# sees a clean down→up instead of a missed click.
_TOUCH_RELEASE_HOLDOFF = 3
_touch_hold = 0
_touch_last = None


def _touch_read():
    """Holdoff wrapper: ``()`` when up, else one-point sequence."""
    global _touch_hold, _touch_last
    pt = touch.read_point(clip=True)
    if pt is not None:
        _touch_hold = _TOUCH_RELEASE_HOLDOFF
        _touch_last = pt
        return (pt,)
    if _touch_hold > 0 and _touch_last is not None:
        _touch_hold -= 1
        return (_touch_last,)
    _touch_last = None
    return ()


# The panel reads turned 180 degrees from the screen at rotation 0: taps on
# targets across it came back mirrored left to right and top to bottom. The
# other rotations turn from there.
touch_rotation_table = (0b110, 0b011, 0b000, 0b101)

touch_read = _touch_read

from board_peripherals import PERIPHERALS, load_peripherals

load_peripherals(globals())
