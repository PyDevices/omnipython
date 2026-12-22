# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Lazy peripheral roles for the Feather ESP32-S3 with RGB Matrix FeatherWing."""

import sys
import boarddev

_PIXEL = 33
_PIXEL_POWER = 21
_MAX17048 = 0x36
_LC709203F = 0x0B

STATUS_LIGHT = boarddev.status_light({"kind": "neopixel", "pin": _PIXEL, "power": _PIXEL_POWER})
PERIPHERALS = frozenset({"i2c", "battery", "wlan", "ble", "pixels", "boot_button"})

_i2c = None


def load_peripherals(ns):
    boarddev.bind_lazy(ns, sys.modules[__name__])


def pixels():
    from machine import Pin
    from neopixel import NeoPixel

    Pin(_PIXEL_POWER, Pin.OUT, value=1)
    return NeoPixel(Pin(_PIXEL, Pin.OUT), 1)


def boot_button():
    from machine import Pin

    return Pin(0, Pin.IN, Pin.PULL_UP)


def i2c():
    global _i2c
    if _i2c is not None:
        return _i2c
    from machine import I2C, Pin

    # Power the STEMMA QT connector and its pullups before using the bus.
    Pin(7, Pin.OUT, value=1)
    _i2c = I2C(0, sda=Pin(3), scl=Pin(4), freq=400_000)
    return _i2c


def battery():
    """The Feather's fuel gauge, a MAX17048 (0x36) or an LC709203F (0x0b),
    whichever answers on the STEMMA QT bus.

    Gives ``voltage`` and ``percent``, and ``charging`` on the MAX17048 only;
    both read None with no battery. The LC709203F is set up for a 500 mAh
    pack. Raises ``RuntimeError`` naming what did answer when neither chip does.
    Not yet proved on hardware."""
    bus = i2c()
    found = bus.scan()
    if _MAX17048 in found:
        from max17048 import MAX17048

        return MAX17048(bus)
    if _LC709203F in found:
        from lc709203f import LC709203F

        return LC709203F(bus)
    raise RuntimeError(
        "no fuel gauge: neither the MAX17048 (0x36) nor the LC709203F (0x0b) answered; I2C saw %s"
        % ([hex(a) for a in found] or "nothing")
    )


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
