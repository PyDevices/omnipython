# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Waveshare ESP32-P4-WIFI6-DEV-KIT with a 7" Raspberry Pi DSI display (800x480) - MicroPython

For the generic 7-inch 800x480 IPS displays sold for the Raspberry Pi's
15-pin DSI connector that work there with no driver installed: they answer
like the official Raspberry Pi display. A microcontroller at I2C 0x45 gives
the official display's ID (0xC3 in register 0x80) and powers the panel when
0x85 is set to 1. It then sets up the board's DSI-to-RGB bridge itself, so
nothing here writes to the bridge. Register 0x86 sets the backlight, 0 to
255, as does the display's own button. Touch is a FocalTech part at 0x38.

The bridge wants what a Raspberry Pi sends this display: RGB888 on one lane
with a continuous HS clock, at the Pi's 750 Mbps with its 1021-pixel lines.
Without the continuous clock the panel stays black; at 650 Mbps with Linux's
own modeline the picture rolls.
"""

import time

from ft6x36 import FT6x36
from machine import I2C, Pin

from displaydev.fbdisplay import FBDisplay

try:
    from mipidsi import Bus, Display
except ImportError as exc:
    raise NotImplementedError("MIPI DSI requires displayif mipidsi cmod (esp32p4 port)") from exc

I2C_SCL = 8
I2C_SDA = 7
PANEL_CTRL = 0x45  # the display's microcontroller
_POWERON = 0x85
_PWM = 0x86

i2c = I2C(1, scl=Pin(I2C_SCL), sda=Pin(I2C_SDA), freq=100_000)

# Panel off while the DSI link starts, then on once the clock runs: the
# microcontroller sets the bridge up when it powers the panel.
i2c.writeto_mem(PANEL_CTRL, _POWERON, b"\x00")
time.sleep_ms(300)

display_bus = Bus(minimum_frequency=750_000_000, num_lanes=1, ldo_chan=3, ldo_voltage_mv=2500)
i2c.writeto_mem(PANEL_CTRL, _POWERON, b"\x01")
time.sleep_ms(300)

fb = Display(
    display_bus,
    b"",
    width=800,
    height=480,
    color_depth=16,
    output_color_depth=24,  # RGB565 in memory, RGB888 on the wire
    pixel_clock_frequency=31_250_000,  # the divider gives 30 MHz, which the bridge takes
    hsync_front_porch=173,
    hsync_pulse_width=2,
    hsync_back_porch=46,
    vsync_front_porch=7,
    vsync_pulse_width=2,
    vsync_back_porch=21,
    non_burst=True,
    continuous_clock=True,
)


def _set_backlight(level):
    i2c.writeto_mem(PANEL_CTRL, _PWM, bytes((int(level * 255),)))


_set_backlight(1.0)

touch = FT6x36(i2c, address=0x38)
# The touch panel reads 180 degrees from the display: the default table
# shifted by two rotations.
touch_rotation_table = (0b110, 0b011, 0b000, 0b101)

display_drv = FBDisplay(fb, backlight=_set_backlight)

touch_read = touch.read_points
touch_fingers = 2  # fingers the panel reports at once, each with its id

from board_peripherals import PERIPHERALS, load_peripherals

load_peripherals(globals())
