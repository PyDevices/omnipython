# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Lazy roles for a generic ESP32 board. PERIPHERALS = lazy roles only.

This is for an ESP32 DevKitC-style board running the generic ESP32
firmware: a classic ESP32 with its USB-serial chip, a Boot button and
nothing else fixed. Pins are from Espressif's DevKitC pinout:

    Boot button       GPIO0, pulled up: low when pressed
    EN button         the chip's enable line; no GPIO

Everything else is wired by whoever built the board, so it gets no role
here. Install the board config for the display that is fitted, such as
``diy_esp32_ili9341_xpt2046`` or ``esp32_wrover_e_st7789_joystick``, in
place of this package; without a display, Home and appdev apps use a
browser display automatically.

Checked on a QT Py ESP32 Pico with nothing attached and no panel: Home on a
``RemoteDisplay``, and ``boot_button``, ``wlan`` and ``ble`` each answer. Not
checked yet: the Boot button pressed by hand, and ``keypad`` with a press.
"""

import sys

import boarddev

PERIPHERALS = frozenset({"boot_button", "wlan", "ble"})

_BOOT = 0


def load_peripherals(ns):
    boarddev.bind_lazy(ns, sys.modules[__name__])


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
