# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Waveshare ESP32-P4-ETH with a 5" 800x480 lcdwiki 5-DSI-A display - MicroPython

The 5-DSI-A answers like the official Raspberry Pi display, so it needs the
same set-up as the generic 7-inch Pi displays. A microcontroller at I2C 0x45
reports the official display's ID (0xC3 in register 0x80) and powers the panel
when 0x85 is set to 1. It then sets up the panel's own DSI-to-RGB bridge, so
nothing here writes to the bridge. Register 0x86 sets the backlight, 0 to 255.
Touch is a FocalTech FT5x06 at 0x38.

The bridge wants what a Raspberry Pi sends it: RGB888 on one lane with a
continuous HS clock, at 750 Mbps with 1021-pixel lines.

Connect the panel to J2 with the 22-pin to 15-pin cable (the lcdwiki "DSI cable
16 cm"), with the contacts facing away from the panel at its end.

Touch reads 180 degrees from the display, so the rotation table is shifted by two,
as on the 7-inch Pi display.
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

i2c.writeto_mem(PANEL_CTRL, _POWERON, b"\x00")
time.sleep_ms(300)

bus = Bus(
    minimum_frequency=750_000_000,
    num_lanes=1,
    ldo_chan=3,  # VDD_MIPI_DPHY
    ldo_voltage_mv=2500,
)
i2c.writeto_mem(PANEL_CTRL, _POWERON, b"\x01")
time.sleep_ms(300)

fb = Display(
    bus,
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

touch = FT6x36(i2c, address=0x38, max_points=5)
# The touch panel reads 180 degrees from the display: the default table
# shifted by two rotations.
touch_rotation_table = (0b110, 0b011, 0b000, 0b101)

display_drv = FBDisplay(fb, backlight=_set_backlight)
touch_read = touch.read_points
touch_fingers = 5  # fingers the panel reports at once, each with its id

from board_peripherals import PERIPHERALS, load_peripherals

load_peripherals(globals())
