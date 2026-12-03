# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""LilyGo T-Embed ST7789 170x320 — CircuitPython

For CircuitPython's lilygo_tembed_esp32s3 board definition. Its board.c starts
the panel as board.DISPLAY; this config releases that display and drives the
same panel with the same orientation as the MicroPython config in
busdisplay/spi/t-embed, so drawing code sees one screen on both interpreters.
"""

import board
import busio
import digitalio
import rotaryio
from displayio import release_displays
from fourwire import FourWire
from st7789 import ST7789


release_displays()

# GPIO46 powers the display, the backlight, the SD card and the amplifier;
# kept as a module name so the pin stays driven.
power_on = digitalio.DigitalInOut(board.IO46)
power_on.switch_to_output(value=True)

# A module name keeps the SPI object alive: FourWire alone doesn't, and the
# panel stops answering once the collector frees it.
spi = busio.SPI(board.TFT_SCK, MOSI=board.TFT_MOSI)
display_bus = FourWire(
    spi,
    command=board.TFT_DC,
    chip_select=board.TFT_CS,
    reset=board.TFT_RST,
    baudrate=40_000_000,
)

display_drv = ST7789(
    display_bus,
    width=170,
    height=320,
    colstart=35,  # the 170 columns sit in the middle of the controller's 240
    rowstart=0,
    rotation=180,  # portrait with the encoder at the bottom, as on MicroPython
    mirrored=True,
    color_depth=16,
    bgr=True,
    reverse_bytes_in_word=True,
    invert=True,
    brightness=1.0,
    backlight_pin=board.TFT_LITE,
    backlight_on_high=True,
)


def _pin(*names):
    for name in names:
        if hasattr(board, name):
            return getattr(board, name)
    raise AttributeError("T-Embed pin not found: {}".format(names))


# LilyGO PIN_ENCODE_A=2, B=1, BTN=0
encoder = rotaryio.IncrementalEncoder(_pin("D2", "IO2", "GP2"), _pin("D1", "IO1", "GP1"))
_encoder_button = digitalio.DigitalInOut(_pin("D0", "IO0", "GP0"))
_encoder_button.switch_to_input(pull=digitalio.Pull.UP)


def encoder_read_func():
    return encoder.position


def encoder_button_func():
    return not _encoder_button.value


encoder_read = encoder_read_func
encoder_button_read = encoder_button_func

from board_peripherals import PERIPHERALS, load_peripherals

load_peripherals(globals())
