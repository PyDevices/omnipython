# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""WT32-SC01 Plus 320x480 ST7796 I80 + FT6x36 — CircuitPython

CircuitPython has no board definition for the WT32-SC01 Plus, so this config
runs on a generic ESP32-S3 build with quad PSRAM (espressif_esp32s3_devkitc_1_n8r2,
or a CircuitPython-compatible build of it) and names its pins by GPIO number
through ``microcontroller.pin``. Pins are from the board's datasheet (Panlee
ZX3D50CE02S-USRC-4832), as in the MicroPython config in busdisplay/i80/wt32sc01-plus.
"""

import busio
import digitalio
from adafruit_focaltouch import Adafruit_FocalTouch
from displayio import release_displays
from microcontroller import pin
from paralleldisplaybus import ParallelBus
from st7796 import ST7796


release_displays()

# The display's and the touch controller's reset lines are both GPIO 4, so it
# is held high here rather than pulsed by the display bus, which could leave
# the touch controller unresponsive.
reset = digitalio.DigitalInOut(pin.GPIO4)
reset.switch_to_output(value=True)

display_bus = ParallelBus(
    data_pins=[pin.GPIO9, pin.GPIO46, pin.GPIO3, pin.GPIO8, pin.GPIO18, pin.GPIO17, pin.GPIO16, pin.GPIO15],
    command=pin.GPIO0,
    # The LCD has no chip-select line, but ParallelBus needs one: GPIO 33,
    # which the board's datasheet gives no use.
    chip_select=pin.GPIO33,
    write=pin.GPIO47,
    # 15 MHz, the ST7796's rated write cycle (66 ns); at 30 MHz the panel shows noise.
    frequency=15_000_000,
)

display_drv = ST7796(
    display_bus,
    width=320,
    height=480,
    colstart=0,
    rowstart=0,
    rotation=0,
    mirrored=False,
    color_depth=16,
    bgr=True,
    reverse_bytes_in_word=True,
    invert=True,
    brightness=1.0,
    backlight_pin=pin.GPIO45,
    backlight_on_high=True,
)
i2c = busio.I2C(pin.GPIO5, pin.GPIO6, frequency=100_000)
touch = Adafruit_FocalTouch(i2c)


def _touch_points():
    touches = touch.touches
    if not touches:
        return ()
    return tuple((t["x"], t["y"], 0, t["id"]) for t in touches)


touch_rotation_table = None

touch_read = _touch_points
touch_fingers = 2  # fingers the panel reports at once, each with its id

from board_peripherals import PERIPHERALS, load_peripherals

load_peripherals(globals())
