# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Waveshare ESP32-P4-WIFI6 (Pico size) with a Pico-ResTouch-LCD-3.5 (MicroPython)

The ESP32-P4-WIFI6 is the Pico-shaped ESP32-P4 board, with an ESP32-C6 for
Wi-Fi and Bluetooth, an ES8311 codec and microphone, a microSD slot and a
2-lane MIPI-CSI camera connector. The Pico-ResTouch-LCD-3.5 plugs into its
Pico header. Pins are the P4's GPIOs, with the Pico header's names:

    display   SPI2: MOSI GP11 = 2, SCK GP10 = 3, CS GP9 = 4, DC GP8 = 5
    touch     CS GP16 = 48, held high
    I2C       SCL 8, SDA 7 (camera, ES8311), which are also GP12 and GP13

The screen is write-only here, so it needs no MISO. The ResTouch's other
pins land on lines this board already uses:

- MISO, GP12, is the board's I2C clock, shared by the touch controller and
  the ResTouch's microSD slot. Neither is used by this config, and the touch
  controller's chip select is held high so it leaves the line alone: left
  floating it holds the clock low, and the camera and codec go quiet.
- The backlight, GP13, is the board's I2C data line. Nothing drives it, and
  the backlight stays on.
- The reset, GP15, is header pin 20, the P4's USB D+ (GPIO25), which some
  firmware uses for its USB device. The driver resets the panel by command
  and leaves that pin alone.

The panel is an ILI9488 behind shift registers, 480x320 in landscape.
Without the ResTouch fitted, the display's writes go nowhere and everything
else works as before.
"""

from ili9488_restouch import ILI9488ResTouch
from machine import Pin
from spibus import SPIBus

# Deselect the touch controller: its data out is the I2C clock.
touch_cs = Pin(48, Pin.OUT, value=1)

display_bus = SPIBus(
    id=2,
    baudrate=20_000_000,  # 40 MHz is more than the shift registers follow
    sck=3,
    mosi=2,
    miso=-1,
    command=5,
    swap_bytes=True,  # the bus swaps each colour as it copies it
    # 64 KB of internal RAM per queued write: a 480x320 frame (300 KB) goes in
    # five. The P4's default, 128 KB, leaves too little in one piece for the
    # H.264 encoder (castif) once Home is running.
    dma=65536,
)

display_drv = ILI9488ResTouch(
    display_bus,
    chip_select=4,  # the driver frames it, so the bus has none
    # The ILI9488 is 320x480 portrait; this turns it to landscape, 480x320.
    width=320,
    height=480,
    colstart=0,
    rowstart=0,
    rotation=270,
    mirrored=False,
    color_depth=16,
    bgr=True,
    reverse_bytes_in_word=False,
    invert=True,
    brightness=1.0,
    # GP13, the backlight, is the board's SDA.
    backlight_pin=None,
    # GP15, the reset, is the P4's USB D+: the driver resets by command.
    reset_pin=None,
    power_pin=None,
)

# With a Pico-Audio stacked as well, swap the comments on these two lines to play through it.
AUDIO = "es8311"  # the board's ES8311, on its own speaker connector
# AUDIO = "pico-audio"  # the Pico-Audio's PCM5101A

from board_peripherals import PERIPHERALS, load_peripherals  # noqa: E402,F401

load_peripherals(globals())
