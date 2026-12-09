# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""LilyGO T-HMI 320x240 (landscape) ST7789 I80 + XPT2046 — CircuitPython

CircuitPython has no board definition for the T-HMI, so this config runs on a
generic ESP32-S3 build with octal PSRAM (espressif_esp32s3_devkitc_1_n8r8, or
a CircuitPython-compatible build of it) and names its pins by GPIO number
through ``microcontroller.pin``. The panel and touch are set up as in the
MicroPython config in busdisplay/i80/t-hmi, so drawing code and taps see one
screen on both interpreters.
"""

import busio
import digitalio
from displayio import release_displays
from microcontroller import pin
from paralleldisplaybus import ParallelBus
from st7789 import ST7789
from xpt2046 import Touch


release_displays()

# The LilyGO power rails (reed switch and battery path); kept as module names
# so the pins stay driven.
power_on = digitalio.DigitalInOut(pin.GPIO14)
power_on.switch_to_output(value=True)
power_enable = digitalio.DigitalInOut(pin.GPIO10)
power_enable.switch_to_output(value=True)

display_bus = ParallelBus(
    data_pins=[pin.GPIO48, pin.GPIO47, pin.GPIO39, pin.GPIO40, pin.GPIO41, pin.GPIO42, pin.GPIO45, pin.GPIO46],
    command=pin.GPIO7,
    chip_select=pin.GPIO6,
    write=pin.GPIO8,
    frequency=15_000_000,  # pixels go missing at the bus's 30 MHz default
)

display_drv = ST7789(
    display_bus,
    width=240,
    height=320,
    colstart=0,
    rowstart=0,
    rotation=90,  # landscape; the panel is 240x320 portrait
    mirrored=True,
    color_depth=16,
    bgr=True,
    reverse_bytes_in_word=True,
    invert=False,
    brightness=1.0,
    backlight_pin=pin.GPIO38,
    backlight_on_high=True,
)

# Resistive touch on its own SPI bus (not the parallel LCD).
touch_spi = busio.SPI(pin.GPIO1, MOSI=pin.GPIO3, MISO=pin.GPIO4)
touch = Touch(touch_spi, cs=pin.GPIO2, int_pin=pin.GPIO9)
# The MicroPython config's calibration; calibrate() takes (height, width) for
# orientation 0 so the points map to the panel's 240x320 portrait.
touch.calibrate(
    xmin=1788,
    xmax=285,
    ymin=1716,
    ymax=76,
    width=320,
    height=240,
    orientation=0,
)

# Resistive contacts drop out briefly; keep the last point for a few polls so
# a tap reads as one clean press and release.
_TOUCH_RELEASE_HOLDOFF = 3
_touch_hold = 0
_touch_last = None


def _touch_read():
    """``()`` when up, else a one-point tuple."""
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


# The panel reads turned 180 degrees from the screen at rotation 0.
touch_rotation_table = (0b110, 0b011, 0b000, 0b101)

touch_read = _touch_read

from board_peripherals import PERIPHERALS, load_peripherals

load_peripherals(globals())
