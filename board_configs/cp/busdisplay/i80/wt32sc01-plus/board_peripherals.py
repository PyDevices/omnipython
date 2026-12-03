# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""board_peripherals for the WT32-SC01 Plus, on CircuitPython.

``sdcard`` is listed so an app that asks ``board_config`` for it gets a clear
answer, but it is not proved on CircuitPython yet and raises
``NotImplementedError``. CircuitPython has no board definition for the
WT32-SC01 Plus, and the GPnn pin names ``board_config`` uses are in no
CircuitPython firmware, so nothing here has run on the board. The
MicroPython config for the same board has the wiring it follows.
"""

import sys

import boarddev

PERIPHERALS = frozenset({"sdcard"})


def load_peripherals(ns):
    boarddev.bind_lazy(ns, sys.modules[__name__])


def sdcard():
    """The microSD slot over SPI (CS 41, MOSI 40, CLK 39, MISO 38), as
    ``sdcardio.SDCard``."""
    raise NotImplementedError(
        "sdcard is not yet proved on CircuitPython: there is no CircuitPython firmware for the WT32-SC01 Plus"
    )
