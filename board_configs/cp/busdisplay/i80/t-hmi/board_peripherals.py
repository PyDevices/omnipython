# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""board_peripherals for the LilyGO T-HMI, on CircuitPython.

These roles are listed so an app that asks ``board_config`` for them gets a
clear answer, but neither is proved on CircuitPython yet: ``i2c`` and
``sdcard``. Each raises ``NotImplementedError``. CircuitPython has no board
definition for the T-HMI, and the GPnn pin names ``board_config`` uses are in
no CircuitPython firmware, so nothing here has run on the board. The
MicroPython config for the same board has the wiring they follow.
"""

import sys

import boarddev

PERIPHERALS = frozenset({"i2c", "sdcard"})

_WHY = "is not yet proved on CircuitPython: there is no CircuitPython firmware for the T-HMI"


def load_peripherals(ns):
    boarddev.bind_lazy(ns, sys.modules[__name__])


def i2c():
    """The expansion I2C on free GPIOs (SDA 17, SCL 18; no onboard STEMMA),
    as ``busio.I2C``."""
    raise NotImplementedError("i2c " + _WHY)


def sdcard():
    """The microSD slot, 1-bit SDMMC (CLK 12, CMD 11, DAT0 13), as
    ``sdioio.SDCard``."""
    raise NotImplementedError("sdcard " + _WHY)
