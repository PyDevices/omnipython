# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Lazy roles for a Raspberry Pi Pico W. PERIPHERALS = lazy roles only.

The Pico W is an RP2040 with 2 MB of flash and a CYW43439 radio (Wi-Fi and
Bluetooth). Pins are from Raspberry Pi's pinout and the firmware's pin table:

    user LED          on the radio's GPIO 0 (``Pin("LED")``), high = on
    BOOTSEL button    on the flash chip's select line, read with
                      ``rp2.bootsel_button()``; no GPIO
    VSYS monitor      GP29 (ADC3), through a divider of three
    radio             GP23, GP24, GP25 and GP29: leave them to it, apart
                      from the VSYS read below
    RUN button        none on the board; the RUN pin resets the chip

It has no display and no other fixed parts. Home and appdev apps can use a
browser display automatically, or install a display's own board config when
one is fitted, such as ``ili9341_pico_uno``.

GP29 is the radio's clock line too. ``vsys`` raises GP25 (the radio's chip
select) before it reads, which keeps the radio's bus quiet for that moment.

Not checked yet: every role below on a board.
"""

import sys

import boarddev

PERIPHERALS = frozenset({"led", "bootsel_button", "vsys", "wlan", "ble"})

_VSYS = 29
_RADIO_CS = 25


def load_peripherals(ns):
    boarddev.bind_lazy(ns, sys.modules[__name__])


def led():
    """The user LED on the radio's GPIO 0, a ``machine.Pin``: ``led(1)`` turns it on."""
    from machine import Pin

    return Pin("LED", Pin.OUT, value=0)


def bootsel_button():
    """The BOOTSEL button, as ``rp2.bootsel_button``: call it, 1 means pressed.

    Reading it briefly stops the flash, so poll it at a human pace.
    """
    import rp2

    return rp2.bootsel_button


def vsys():
    """The supply voltage at VSYS, through the divider on GP29 (``voltage`` in volts)."""
    from machine import Pin

    from battery_adc import BatteryADC

    Pin(_RADIO_CS, Pin.OUT, value=1)
    return BatteryADC(_VSYS, scale=3.0)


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
