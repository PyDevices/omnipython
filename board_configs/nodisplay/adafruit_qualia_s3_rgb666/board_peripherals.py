# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Lazy roles for the Adafruit Qualia ESP32-S3 RGB666. PERIPHERALS = lazy roles only.

The Qualia is an ESP32-S3 with 16 MB of flash and 8 MB of octal PSRAM, a
USB-C port, and a 40-pin RGB connector for a dot-clock panel. This package
is for one with no panel fitted. Pins are from Adafruit's pinout:

    Boot button       GPIO0, pulled up: low when pressed
    I2C               SDA GPIO8, SCL GPIO18: the STEMMA QT port, and the
                      PCA9554 expander at 0x3f on the same bus
    expander input 5  Up button, low when pressed
    expander input 6  Down button, low when pressed
    reset button      the chip's enable line; no GPIO

The expander's other pins drive the panel (clock, chip select, reset,
backlight and data for its start-up sequence), so this package leaves them
as inputs. GPIO0 is also a panel data line: a panel's own board config
takes it back. Revision B boards have the expander at 0x38, not 0x3f.

It has no display. Home and appdev apps can use a browser display
automatically. Install ``qualia_tl040hds20`` in place of this package
when the 4.0" 720x720 panel is fitted.

Checked on a board with no panel fitted: Home on a browser display, and each
role below answers. Not checked yet: the Boot, Up and Down buttons by hand,
and a device on the STEMMA QT port.
"""

import sys

import boarddev

PERIPHERALS = frozenset({"boot_button", "i2c", "io_expander", "wlan", "ble"})

_BOOT = 0
_SDA = 8
_SCL = 18
_EXPANDER = 0x3F
_UP = 5
_DOWN = 6


def load_peripherals(ns):
    boarddev.bind_lazy(ns, sys.modules[__name__])


def boot_button():
    """The Boot button (GPIO0, ``value()`` 0 when pressed).

    It is a strap at reset: holding it through a reset starts the
    bootloader, so a program reads it only after boot.
    """
    from machine import Pin

    return Pin(_BOOT, Pin.IN, Pin.PULL_UP)


def i2c():
    """The I2C bus of the STEMMA QT port and the expander, at 400 kHz."""
    from machine import I2C, Pin

    return I2C(0, sda=Pin(_SDA), scl=Pin(_SCL), freq=400_000)


def io_expander():
    """The PCA9554 at 0x3f, a ``pca9554.PCA9554`` with every pin an input."""
    from pca9554 import PCA9554

    return PCA9554(i2c(), address=_EXPANDER)


def keypad():
    """Boot as Enter and the expander's Up and Down buttons, for a board config to give the app as ``keypad``."""
    import keycodes
    from keypad_gpio import GPIOButtons
    from machine import Pin

    expander = io_expander()
    return GPIOButtons(
        {
            "boot": (boot_button(), keycodes.K_RETURN),
            "up": (expander.Pin(_UP, Pin.IN), keycodes.K_UP),
            "down": (expander.Pin(_DOWN, Pin.IN), keycodes.K_DOWN),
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
