# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Lazy roles for the Hosyond ESP32-S3 2.8" touch display.

Each role is constructed on first use:

    RGB LED           one WS2812 on GPIO42 (``pixels``)
    microSD           SDMMC 4-bit: CLK 38, CMD 40, D0 39, D1 41, D2 48, D3 47
    battery           GPIO9, read as a voltage with a 1:2 divider
    BOOT button       GPIO0, low when pressed
    I2C               SDA 16, SCL 15: touch, audio codec and the header

The speaker amplifier (enable GPIO1, low to enable) and its ES8311 codec
(I2S MCLK 4, SCLK 5, LRCK 7, data out 8, data in 6) aren't wired up yet,
so there is no audio role.

``sdcard`` is ``machine.SDCard``; mount it yourself::

    os.mount(board_config.sdcard, "/sd")
"""

import sys

import boarddev

PERIPHERALS = frozenset({"pixels", "sdcard", "battery", "boot_button", "i2c", "wlan", "ble"})

_PIXEL = 42
_BAT_ADC = 9
_BOOT = 0

STATUS_LIGHT = boarddev.status_light({"kind": "neopixel", "pin": _PIXEL})


def load_peripherals(ns):
    boarddev.bind_lazy(ns, sys.modules[__name__])


def pixels():
    """The RGB LED as a one-pixel ``neopixel.NeoPixel``."""
    from machine import Pin
    from neopixel import NeoPixel

    return NeoPixel(Pin(_PIXEL), 1)


def sdcard():
    """microSD on the 4-bit SDMMC bus."""
    from machine import SDCard

    return SDCard(slot=1, width=4, sck=38, cmd=40, data=(39, 41, 48, 47))


def battery():
    """LiPo voltage on GPIO9 through a 1:2 divider."""
    from battery_adc import BatteryADC

    return BatteryADC(_BAT_ADC, scale=2.0)


def boot_button():
    """The BOOT button (GPIO0, ``value()`` 0 when pressed)."""
    from machine import Pin

    return Pin(_BOOT, Pin.IN, Pin.PULL_UP)


def i2c():
    """The board I2C bus: touch, audio codec and the header."""
    import board_config as bc

    return bc.i2c


def wlan():
    import network

    return network.WLAN(network.STA_IF)


def ble():
    # A bledev adapter (docs/guides/bluetooth-le.md). It also answers every
    # bluetooth.BLE method; without bledev, the raw radio.
    try:
        import bledev.mpble
    except ImportError:
        import bluetooth

        return bluetooth.BLE()
    return bledev.mpble.get()
