# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Lazy constructors for the 3.5" TFT FeatherWing on a FeatherS3. PERIPHERALS = lazy roles only."""
import boarddev
import sys

PERIPHERALS = frozenset({"i2c", "wlan", "ble"})
STATUS_LIGHT = boarddev.status_light({"kind": "neopixel", "pin": 40, "power": 39})


def load_peripherals(ns):
    boarddev.bind_lazy(ns, sys.modules[__name__])


def i2c():
    """The FeatherS3's STEMMA QT / I2C: SDA GPIO8, SCL GPIO9."""
    from machine import I2C, Pin

    return I2C(0, sda=Pin(8), scl=Pin(9), freq=400_000)


def wlan():
    import network

    return network.WLAN(network.STA_IF)


def ble():
    # A bledev adapter (docs/guides/bluetooth-le.md). It also answers every bluetooth.BLE
    # method, so code written for the raw radio keeps working. Without bledev
    # (or aioble) installed, the raw radio, as before.
    try:
        import bledev.mpble
    except ImportError:
        import bluetooth

        return bluetooth.BLE()
    return bledev.mpble.get()
