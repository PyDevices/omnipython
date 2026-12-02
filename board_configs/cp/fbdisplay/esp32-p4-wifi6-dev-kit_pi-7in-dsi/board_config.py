# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Waveshare ESP32-P4-WIFI6-DEV-KIT with a 7" Raspberry Pi DSI display (800x480) - CircuitPython

The same display and the same settings as the MicroPython config in
fbdisplay/esp32-p4-wifi6-dev-kit_pi-7in-dsi; its docstring has the story.
In short: a microcontroller at I2C 0x45 answers like the official Raspberry
Pi display, powers the panel on register 0x85 and sets up its own DSI-to-RGB
bridge, so nothing here writes to the bridge. Register 0x86 sets the
backlight, 0 to 255. Touch is a FocalTech part at 0x38. The bridge wants
RGB888 on one lane at 750 Mbps with a continuous HS clock, from a 16-bit
framebuffer.

Needs a CircuitPython-compatible build whose mipidsi.Display takes
output_color_depth, non_burst and continuous_clock (omnipython-builds'
CircuitPython patches). The board's other devices come from
board_peripherals.
"""

import time

import displayio
import framebufferio
import mipidsi
import supervisor
from ft6x36 import FT6x36

import board_peripherals
from displaydev.fbdisplay import FBDisplay

displayio.release_displays()

PANEL_CTRL = 0x45  # the display's microcontroller
_POWERON = 0x85
_PWM = 0x86

i2c = board_peripherals.i2c()
_regs = board_peripherals._I2CMem(i2c)

# Panel off while the DSI link starts, then on once the clock runs: the
# microcontroller sets the bridge up when it powers the panel.
_regs.writeto_mem(PANEL_CTRL, _POWERON, b"\x00")
time.sleep(0.3)

display_bus = mipidsi.Bus(minimum_frequency=750_000_000, num_lanes=1)
_regs.writeto_mem(PANEL_CTRL, _POWERON, b"\x01")
time.sleep(0.3)

fb = mipidsi.Display(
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
_regs.writeto_mem(PANEL_CTRL, _PWM, b"\xff")  # backlight, 0-255

# Paint into a Bitmap that the FramebufferDisplay composites onto the panel,
# the Qualia path (cp/fbdisplay/esp32-s3-touch-lcd-7 does the same). Our group
# is the root group, so the REPL isn't shown here while an app runs; set
# display.root_group = displayio.CIRCUITPYTHON_TERMINAL to see it.
display = framebufferio.FramebufferDisplay(fb, auto_refresh=True)
_bitmap = displayio.Bitmap(800, 480, 65535)
_group = displayio.Group()
_group.append(
    displayio.TileGrid(
        _bitmap,
        pixel_shader=displayio.ColorConverter(input_colorspace=displayio.Colorspace.RGB565),
    )
)
display.root_group = _group
# Nor the status line: drawing it on the panel stalls audio the same way.
supervisor.status_bar.display = False

display_drv = FBDisplay(fb, bitmap=_bitmap, display=display)

# TOUCH UNPROVEN ON CIRCUITPYTHON (2026-12-01): the controller answers at 0x38
# and reads no contacts when idle, but no taps have been read on this build.
# The same panel and table are proven on MicroPython.
touch = FT6x36(_regs, address=0x38)
# The touch panel reads 180 degrees from the display: the default table
# shifted by two rotations.
touch_rotation_table = (0b110, 0b011, 0b000, 0b101)

touch_read = touch.read_points
