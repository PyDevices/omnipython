# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Lazy roles for the Seeed Studio XIAO ESP32S3. PERIPHERALS = lazy roles only.

The XIAO ESP32S3 is an ESP32-S3 (Wi-Fi, Bluetooth LE) with 8 MB of flash and
8 MB of PSRAM, a USB-C port on the chip's own USB, and a LiPo charger. Pins
are from Seeed's pin table:

    user LED          GPIO21, yellow, low to light
    BOOT button       GPIO0, low when pressed
    I2C               D4 SDA (GPIO5), D5 SCL (GPIO6)
    antenna           Wi-Fi and Bluetooth through the U.FL connector; fit
                      the antenna before using either

It has no display, no audio and no battery sense. Home and appdev apps can use
a browser display automatically, or install a display's own config when one is
fitted.
"""

import sys

import boarddev

PERIPHERALS = frozenset({"led", "boot_button", "i2c", "wlan", "ble"})

_LED = 21
_BOOT = 0
_SDA = 5  # D4
_SCL = 6  # D5

STATUS_LIGHT = boarddev.status_light({"kind": "led", "pin": _LED})


def load_peripherals(ns):
    boarddev.bind_lazy(ns, sys.modules[__name__])


def led():
    """The yellow user LED as a ``machine.Signal``: ``on()`` lights it."""
    from machine import Pin, Signal

    return Signal(Pin(_LED, Pin.OUT, value=1), invert=True)


def boot_button():
    """The BOOT button (GPIO0, ``value()`` 0 when pressed)."""
    from machine import Pin

    return Pin(_BOOT, Pin.IN, Pin.PULL_UP)


def keypad():
    """The BOOT button as the Enter key, for a board config to give the app as ``keypad``."""
    import keycodes
    from keypad_gpio import GPIOButtons
    from machine import Pin

    return GPIOButtons({"boot": (Pin(_BOOT, Pin.IN, Pin.PULL_UP), keycodes.K_RETURN)})


def i2c():
    """The I2C bus on D4 and D5, at 400 kHz."""
    from machine import I2C, Pin

    return I2C(0, sda=Pin(_SDA), scl=Pin(_SCL), freq=400_000)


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
