# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Lazy roles for an Adafruit MatrixPortal S3 with no matrix. PERIPHERALS = lazy roles only.

The MatrixPortal S3 is an ESP32-S3 with 8 MB of flash and 2 MB of PSRAM,
made to drive HUB75 panels. Pins are from Adafruit's pinout and the
``matrixportal_s3_64x64`` board config:

    Up button         GPIO6, low when pressed
    Down button       GPIO7, low when pressed
    NeoPixel          GPIO4
    status LED        GPIO13, high = on
    STEMMA QT / I2C   SDA GPIO16, SCL GPIO15
    LIS3DH            on that I2C bus at 0x19 (0x18 if the address pin is low)
    reset button      the chip's enable line; no GPIO

The HUB75 connector's pins are left to the panel's own board config,
``matrixportal_s3_64x64``, which replaces this package.

Not checked yet: every role below on a board.
"""

import sys

import boarddev

PERIPHERALS = frozenset({"pixels", "led", "i2c", "accelerometer", "wlan", "ble"})

_UP = 6
_DOWN = 7
_PIXEL = 4
_LED = 13
_SDA = 16
_SCL = 15

STATUS_LIGHT = boarddev.status_light({"kind": "neopixel", "pin": _PIXEL})

_i2c = None


def load_peripherals(ns):
    boarddev.bind_lazy(ns, sys.modules[__name__])


def pixels():
    """The NeoPixel, as a one-pixel ``neopixel.NeoPixel``."""
    from machine import Pin
    from neopixel import NeoPixel

    return NeoPixel(Pin(_PIXEL, Pin.OUT), 1)


def led():
    """The status LED on GPIO13, a ``machine.Pin``: ``led(1)`` turns it on."""
    from machine import Pin

    return Pin(_LED, Pin.OUT, value=0)


def i2c():
    """The STEMMA QT connector's I2C, at 400 kHz. The accelerometer shares it."""
    global _i2c
    if _i2c is None:
        from machine import I2C, Pin

        _i2c = I2C(0, sda=Pin(_SDA), scl=Pin(_SCL), freq=400_000)
    return _i2c


def accelerometer():
    """The LIS3DH accelerometer, through its driver: ``(x, y, z)`` in g."""
    from lis3dh import LIS3DH

    bus = i2c()
    for addr in (0x19, 0x18):
        try:
            return LIS3DH(bus, address=addr)
        except OSError:
            continue
    raise OSError("LIS3DH not found on the MatrixPortal S3 I2C")


def keypad():
    """Up and Down as the arrow keys, for a board config to give the app as ``keypad``."""
    import keycodes
    from keypad_gpio import GPIOButtons
    from machine import Pin

    # The board's own resistors hold both pins high (unproven).
    return GPIOButtons(
        {
            "up": (Pin(_UP, Pin.IN), keycodes.K_UP),
            "down": (Pin(_DOWN, Pin.IN), keycodes.K_DOWN),
        }
    )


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
