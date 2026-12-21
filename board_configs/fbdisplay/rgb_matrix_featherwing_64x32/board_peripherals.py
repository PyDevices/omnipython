# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Lazy peripheral roles for the Feather ESP32-S3 with RGB Matrix FeatherWing."""

import sys
import boarddev

PERIPHERALS = frozenset({"i2c", "wlan", "ble"})


def load_peripherals(ns):
    boarddev.bind_lazy(ns, sys.modules[__name__])


def i2c():
    from machine import I2C, Pin

    # Power the STEMMA QT connector and its pullups before using the bus.
    Pin(7, Pin.OUT, value=1)
    return I2C(0, sda=Pin(3), scl=Pin(4), freq=400_000)


def wlan():
    import network

    return network.WLAN(network.STA_IF)


def ble():
    try:
        import bledev.mpble
    except ImportError:
        import bluetooth

        return bluetooth.BLE()
    return bledev.mpble.get()
