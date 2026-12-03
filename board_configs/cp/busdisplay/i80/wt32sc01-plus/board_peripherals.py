# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""board_peripherals for the WT32-SC01 Plus, on CircuitPython.

Pins are named through ``microcontroller.pin``, as in ``board_config``: the
WT32-SC01 Plus runs a generic ESP32-S3 build.
"""

import sys

import boarddev
from microcontroller import pin

PERIPHERALS = frozenset({"sdcard"})


def load_peripherals(ns):
    boarddev.bind_lazy(ns, sys.modules[__name__])


def sdcard():
    """The microSD slot over SPI (CS 41, MOSI 40, CLK 39, MISO 38), as
    ``sdcardio.SDCard``."""
    import busio
    import sdcardio

    spi = busio.SPI(pin.GPIO39, MOSI=pin.GPIO40, MISO=pin.GPIO38)
    return sdcardio.SDCard(spi, pin.GPIO41, baudrate=1_000_000)
