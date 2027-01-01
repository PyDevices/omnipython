# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Lazy roles for an Unexpected Maker FeatherS3 with nothing fitted. PERIPHERALS = lazy roles only.

The FeatherS3 is an ESP32-S3 with 16 MB of flash, 8 MB of PSRAM, native USB
and a LiPo charger. Pins are from Unexpected Maker's pinout and its
MicroPython helper:

    Boot button       GPIO0, pulled up: low when pressed
    RGB LED           data GPIO40, powered by the second LDO
    second LDO        enable GPIO39: it also feeds the RGB LED
    blue LED          GPIO13, high = on
    battery voltage   GPIO2 (ADC), through a 442k over 160k divider
    VBUS sense        GPIO34, high when USB power is present
    ambient light     GPIO4 (ADC), the on-board light sensor
    STEMMA QT / I2C   SDA GPIO8, SCL GPIO9
    Feather SPI       SCK GPIO36, MOSI GPIO35, MISO GPIO37
    reset button      the chip's enable line; no GPIO

It has no display. Home and appdev apps can use a browser display
automatically, or install a display's own board config when one is fitted,
such as ``pitft_hx8357_featherwing_on_feathers3``, which replaces this
package.

Checked on a FeatherS3 with nothing on the STEMMA QT port: Home on a
browser display, and each role below answers. A scan of the I2C bus
(hardware and software, at 10, 100 and 400 kHz) finds no device. An Adafruit 3.5 inch
TFT FeatherWing was fitted but not driven; its STMPE610 touch chip answers on
the SPI bus with CS on GPIO38 (chip ID 0x0811). Not checked yet: the Boot
button pressed by hand, a device on the STEMMA QT port, and the battery with a
cell attached.
"""

import sys

import boarddev

PERIPHERALS = frozenset(
    {"pixels", "led", "boot_button", "i2c", "spi", "battery", "vbus", "light", "wlan", "ble"}
)

_BOOT = 0
_PIXEL = 40
_LDO2 = 39  # second LDO enable; also powers the RGB LED
_LED = 13
_BATTERY = 2
_VBUS = 34
_LIGHT = 4
_SDA = 8
_SCL = 9

STATUS_LIGHT = boarddev.status_light({"kind": "neopixel", "pin": _PIXEL, "power": _LDO2})


def load_peripherals(ns):
    boarddev.bind_lazy(ns, sys.modules[__name__])


def pixels():
    """The RGB LED, as a one-pixel ``neopixel.NeoPixel``, with the second LDO on."""
    from machine import Pin
    from neopixel import NeoPixel

    Pin(_LDO2, Pin.OUT, value=1)
    return NeoPixel(Pin(_PIXEL, Pin.OUT), 1)


def led():
    """The blue LED on GPIO13, a ``machine.Pin``: ``led(1)`` turns it on."""
    from machine import Pin

    return Pin(_LED, Pin.OUT, value=0)


def boot_button():
    """The Boot button (GPIO0, ``value()`` 0 when pressed).

    It is a strap at reset: holding it through a reset starts the
    bootloader, so a program reads it only after boot.
    """
    from machine import Pin

    return Pin(_BOOT, Pin.IN, Pin.PULL_UP)


def i2c():
    """The STEMMA QT connector's I2C, at 400 kHz."""
    from machine import I2C, Pin

    return I2C(0, sda=Pin(_SDA), scl=Pin(_SCL), freq=400_000)


def spi():
    """The Feather SPI bus (SCK GPIO36, MOSI GPIO35, MISO GPIO37), at 1 MHz."""
    from machine import SPI, Pin

    return SPI(1, baudrate=1_000_000, sck=Pin(36), mosi=Pin(35), miso=Pin(37))


def battery():
    """The LiPo's voltage, through the divider on GPIO2 (``voltage`` in volts).

    The divider is 442k over 160k. With no cell fitted and USB power on,
    it reads the charger's output, about 4.2 V.
    """
    from battery_adc import BatteryADC

    return BatteryADC(_BATTERY, scale=3.7624)


def vbus():
    """The VBUS sense input (GPIO34): ``value()`` is 1 when USB power is present."""
    from machine import Pin

    return Pin(_VBUS, Pin.IN)


def light():
    """The ambient light sensor on GPIO4, a ``machine.ADC``: a brighter room reads higher."""
    from machine import ADC, Pin

    return ADC(Pin(_LIGHT))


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
