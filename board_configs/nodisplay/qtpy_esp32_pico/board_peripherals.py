# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Lazy roles for a bare Adafruit QT Py ESP32 Pico. PERIPHERALS = lazy roles only.

The QT Py ESP32 Pico is a classic ESP32 (ESP32-PICO-MINI-02) with 8 MB of
flash, 2 MB of PSRAM and a USB-C port through a CH9102. Pins are from
Adafruit's pinout:

    NeoPixel          GPIO5, powered through GPIO8
    STEMMA QT / I2C   SDA1 GPIO22, SCL1 GPIO19
    Boot button       GPIO0, pulled up: low when pressed
    reset button      the chip's enable line; no GPIO

The pads' own I2C (SDA GPIO4, SCL GPIO33), SPI and UART are left to
whatever is wired to them.

It has no display. Install the ``remote-display`` board config beside this
package for a screen in a web browser, or a display's own board config when
one is fitted, such as ``ili9341_eyespi_qtpy_esp32``. With an Audio BFF on
its pads, install ``qtpy_esp32_pico_audio_bff`` instead of this package.

Checked on a board with nothing on its pins or STEMMA QT port: Home on a
``RemoteDisplay``, and each role below answers. Not checked yet: the
NeoPixel's colour by eye, the Boot button by hand, and a device on the
STEMMA QT port.
"""

import sys

import boarddev

PERIPHERALS = frozenset({"pixels", "boot_button", "i2c", "wlan", "ble"})

_PIXEL = 5
_PIXEL_POWER = 8
_BOOT = 0
_SDA = 22  # SDA1, the STEMMA QT port
_SCL = 19  # SCL1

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
    from omnipython import keys
    from keypad_gpio import GPIOButtons
    from machine import Pin

    return GPIOButtons({"boot": (Pin(_BOOT, Pin.IN, Pin.PULL_UP), keys.K_RETURN)})


def i2c():
    """The STEMMA QT connector's I2C, at 400 kHz."""
    from machine import I2C, Pin

    return I2C(1, sda=Pin(_SDA), scl=Pin(_SCL), freq=400_000)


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
