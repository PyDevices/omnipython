# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Hosyond ESP32-S3 2.8" 240x320 capacitive touch display (ILI9341, FT6336).

The panel is an ILI9341 on SPI (SCK 12, MOSI 11, MISO 13, chip select 10,
data/command 46). Its reset shares the chip's reset line and the backlight is
GPIO45, high to light. The FT6336 touch controller is on I2C (SDA 16, SCL 15)
with its reset on GPIO18 and its interrupt on GPIO17; the audio codec shares
that bus.

``board_peripherals`` adds the RGB LED (``pixels``), the microSD slot
(``sdcard``), the battery (``battery``), the BOOT button (``boot_button``),
the I2C bus (``i2c``), Wi-Fi (``wlan``) and Bluetooth (``ble``), and the
speaker and microphone through the ES8311 codec (``audio_out``, ``pcm_out``,
``pcm_in``), which runs from the bit clock on stock MicroPython.

Checked on a board: the panel draws, the FT6336 answers on I2C, and every role
above opens except ``sdcard``, which was tried with no card in the slot. Not
checked: a finger on the glass (the touch rotation table is the common one for
this panel's rotation 0), a card, the LED by eye and a real battery.
"""

from ft6x36 import FT6x36
from ili9341 import ILI9341
from machine import I2C, Pin
from spibus import SPIBus

# SPI(1) is the S3's IOMUX host for 11, 12 and 13, so the bus runs at full speed.
display_bus = SPIBus(
    id=1,
    baudrate=40_000_000,
    sck=12,
    mosi=11,
    miso=13,
    command=46,
    chip_select=10,
)

display_drv = ILI9341(
    display_bus,
    width=240,
    height=320,
    colstart=0,
    rowstart=0,
    rotation=0,
    mirrored=False,
    color_depth=16,
    bgr=True,
    reverse_bytes_in_word=True,
    invert=True,
    brightness=1.0,
    backlight_pin=45,
    backlight_on_high=True,
)

# The touch reset is a GPIO: release it before the first read.
_touch_reset = Pin(18, Pin.OUT, value=1)
i2c = I2C(0, sda=Pin(16), scl=Pin(15), freq=400_000)
touch = FT6x36(i2c)
touch_rotation_table = (0, 5, 6, 3)

touch_read = touch.read_points
touch_fingers = 2  # fingers the panel reports at once, each with its id

from board_peripherals import PERIPHERALS, load_peripherals  # noqa: F401  (re-exported for apps)

load_peripherals(globals())
