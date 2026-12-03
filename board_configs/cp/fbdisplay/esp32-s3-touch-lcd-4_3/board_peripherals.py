# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""board_peripherals for the Waveshare ESP32-S3-Touch-LCD-4.3, on CircuitPython.

These roles are listed so an app that asks ``board_config`` for them gets a
clear answer, but none is proved on CircuitPython yet: ``can``, ``rs485``
and ``sdcard``. Each raises ``NotImplementedError``. The MicroPython config
for the same board has the wiring they follow.
"""

import sys

import boarddev

PERIPHERALS = frozenset({"can", "rs485", "sdcard"})


def load_peripherals(ns):
    boarddev.bind_lazy(ns, sys.modules[__name__])


def can():
    """The TJA1051 transceiver on GPIO20 (TX) and GPIO19 (RX), as
    ``canio.CAN``, after the CH422G's EXIO5 is driven high to select CAN.
    That hands the second USB-C connector to the transceiver, so the board's
    native USB goes away for as long as CAN is selected."""
    raise NotImplementedError("can is not yet proved on CircuitPython on this board")


def rs485():
    """The SP3485 auto-direction transceiver on GPIO16 (TX) and GPIO15 (RX),
    as ``busio.UART`` at 115200 baud. It keys itself from TX, so it hears
    nothing while it sends."""
    raise NotImplementedError("rs485 is not yet proved on CircuitPython on this board")


def sdcard():
    """The microSD slot over SPI (SCK 12, MOSI 11, MISO 13), as
    ``sdcardio.SDCard``. Its chip select is the CH422G's EXIO4, not a GPIO,
    so it needs a chip select the expander drives."""
    raise NotImplementedError("sdcard is not yet proved on CircuitPython on this board")
