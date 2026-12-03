# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""board_peripherals for the LilyGO T-HMI, on CircuitPython.

Pins are named through ``microcontroller.pin``, as in ``board_config``: the
T-HMI runs a generic ESP32-S3 build.
"""

import sys

import boarddev
from microcontroller import pin

PERIPHERALS = frozenset({"i2c", "sdcard"})


def load_peripherals(ns):
    boarddev.bind_lazy(ns, sys.modules[__name__])


def i2c():
    """The expansion I2C on free GPIOs (SDA 17, SCL 18; no onboard STEMMA),
    as ``busio.I2C``."""
    import busio

    return busio.I2C(pin.GPIO18, pin.GPIO17, frequency=400_000)


def sdcard():
    """The microSD slot, 1-bit SDMMC (CLK 12, CMD 11, DAT0 13), as
    ``sdioio.SDCard``."""
    import sdioio

    return sdioio.SDCard(clock=pin.GPIO12, command=pin.GPIO11, data=[pin.GPIO13], frequency=25_000_000)
