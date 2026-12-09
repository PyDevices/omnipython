# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Show colour bars on an HDMI monitor through an LT8912B bridge.

Sets the bridge up for 1280x720 at 60 Hz, starts DSI video from the board
and draws eight colour bars into the framebuffer. `LT8912B` takes the same
arguments as Adafruit's CircuitPython driver; ``fit()`` turns a standard
mode into timing the ESP32-P4 can send. Success is the bars on the monitor
and ``HDMI cable connected: True``.

Needs: an ESP32-P4 board with its DSI connector cabled to an LT8912B board
(Adafruit's, for example), firmware whose ``mipidsi.Display`` takes
``output_color_depth`` and ``low_power_blanking``, a monitor on the HDMI
port, and the lt8912b driver (``omip.install("lt8912b")``).

Run it:

    mpremote run lt8912b_simpletest.py

Tested on: Waveshare ESP32-P4-WIFI6 with Adafruit's LT8912B board (6539) and
a TV, on MicroPython 1.30 preview.
"""

from machine import I2C, Pin
from mipidsi import Bus

from lt8912b import LT8912B, MODES, check, fit

# Change these to match your setup.
I2C_SCL = 8  # the DSI connector's I2C on Waveshare's ESP32-P4 boards
I2C_SDA = 7
RESET_PIN = None  # the GPIO wired to the bridge's RST pad, or None
NUM_LANES = 2
MODE = "1280x720p60"  # a name from lt8912b.MODES
LDO_CHANNEL = 3  # the ESP32-P4 LDO that powers the DSI PHY on Waveshare's boards
LDO_MV = 2500

# Fit the mode to a pixel clock the board can make, and find the lane rate
# its RGB888 video needs.
mode = fit(MODES[MODE])
lane_rate = check(mode, NUM_LANES)

# Open I2C at 100 kHz: faster, the adapter's level shifters corrupt some of
# the bridge's writes.
i2c = I2C(1, scl=Pin(I2C_SCL), sda=Pin(I2C_SDA), freq=100_000)
bus = Bus(minimum_frequency=lane_rate, num_lanes=NUM_LANES, ldo_chan=LDO_CHANNEL, ldo_voltage_mv=LDO_MV)

# The bridge configures itself, starts DSI video, then locks to it.
bridge = LT8912B(bus, i2c, reset=None if RESET_PIN is None else Pin(RESET_PIN), **mode.timing())

# Draw eight vertical colour bars, in RGB565: white, yellow, cyan, green,
# magenta, red, blue and black.
COLORS = (0xFFFF, 0xFFE0, 0x07FF, 0x07E0, 0xF81F, 0xF800, 0x001F, 0x0000)
bar_width = bridge.width // len(COLORS)
for index, color in enumerate(COLORS):
    left = index * bar_width
    right = bridge.width if index == len(COLORS) - 1 else left + bar_width
    bridge.fill_rect(left, 0, right - left, bridge.height, color)

# Send the framebuffer to the screen.
bridge.refresh()
print("Colour bars displayed. HDMI cable connected:", bridge.hot_plug_detected)
