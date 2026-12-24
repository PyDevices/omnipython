# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Lazy roles for a bare Adafruit QT Py ESP32-S3. PERIPHERALS = lazy roles only.

The QT Py ESP32-S3 is an ESP32-S3 with native USB, 8 MB of flash and, on the
2 MB PSRAM version, 2 MB of PSRAM. Pins are from Adafruit's pinout:

    Boot button       GPIO0, pulled up: low when pressed
    NeoPixel          GPIO39, powered through GPIO38
    STEMMA QT / I2C   SDA1 GPIO41, SCL1 GPIO40
    SPI               SCK GPIO36, MOSI GPIO35, MISO GPIO37
    reset button      the chip's enable line; no GPIO

The pads' own I2C (SDA GPIO7, SCL GPIO6) is left to whatever is wired to
it: the EyeSPI display configs put their touch controller there.

It has no display. Home and appdev apps can use a browser display
automatically, or install a display's own board config when one is fitted,
such as ``ili9341_eyespi_qtpy_esp32s3`` or ``seeed_gc9a01_on_qtpy_esp32s3``,
which replace this package.

Not checked yet: every role below on a board.
"""

import sys

import boarddev

PERIPHERALS = frozenset({"pixels", "boot_button", "i2c", "spi", "wlan", "ble"})

_BOOT = 0
_PIXEL = 39
_PIXEL_POWER = 38
_SDA = 41  # SDA1, the STEMMA QT port
_SCL = 40  # SCL1

STATUS_LIGHT = boarddev.status_light({"kind": "neopixel", "pin": _PIXEL, "power": _PIXEL_POWER})


def load_peripherals(ns):
    boarddev.bind_lazy(ns, sys.modules[__name__])


def pixels():
    """The NeoPixel, as a one-pixel ``neopixel.NeoPixel``, with its power on.

    Example:
        ``pixels[0] = (0, 32, 0); pixels.write()`` lights it green.
    """
    from machine import Pin
    from neopixel import NeoPixel

    Pin(_PIXEL_POWER, Pin.OUT, value=1)
    return NeoPixel(Pin(_PIXEL, Pin.OUT), 1)


def boot_button():
    """The Boot button (GPIO0, ``value()`` 0 when pressed).

    It is a strap at reset: holding it through a reset starts the
    bootloader, so a program reads it only after boot.
    """
    from machine import Pin

    return Pin(_BOOT, Pin.IN, Pin.PULL_UP)


def keypad():
    """The Boot button as the Enter key, for a board config to give the app as ``keypad``."""
    import keycodes
    from keypad_gpio import GPIOButtons
    from machine import Pin

    return GPIOButtons({"boot": (Pin(_BOOT, Pin.IN, Pin.PULL_UP), keycodes.K_RETURN)})


def i2c():
    """The STEMMA QT connector's I2C, at 400 kHz."""
    from machine import I2C, Pin

    return I2C(1, sda=Pin(_SDA), scl=Pin(_SCL), freq=400_000)


def spi():
    """The SPI bus on the SCK, MOSI and MISO pads (GPIO36, 35, 37), at 1 MHz."""
    from machine import SPI, Pin

    return SPI(1, baudrate=1_000_000, sck=Pin(36), mosi=Pin(35), miso=Pin(37))


def wlan():
    import network

    return network.WLAN(network.STA_IF)


def ble():
    # A bledev adapter (docs/guides/bluetooth-le.md). It also answers every
    # bluetooth.BLE method, so code written for the raw radio keeps working.
    # Without bledev (or aioble) installed, the raw radio.
    try:
        import bledev.mpble
    except ImportError:
        import bluetooth

        return bluetooth.BLE()
    return bledev.mpble.get()
