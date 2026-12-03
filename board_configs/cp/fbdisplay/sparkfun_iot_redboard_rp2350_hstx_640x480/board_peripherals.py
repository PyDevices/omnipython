# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""board_peripherals for the SparkFun IoT RedBoard RP2350, on CircuitPython.

These roles are listed so an app that asks ``board_config`` for them gets a
clear answer, but none is proved on CircuitPython yet: ``i2c``, ``led``,
``sdcard``. Each raises ``NotImplementedError`` and its docstring says what
CircuitPython would drive and where. The MicroPython config for the same board
has the wiring they follow.
"""

import sys

import boarddev

PERIPHERALS = frozenset(
    {"i2c", "led", "sdcard"}
)


def load_peripherals(ns):
    boarddev.bind_lazy(ns, sys.modules[__name__])


def i2c():
    """The board I2C (SDA GPIO4, SCL GPIO5), as ``board.I2C()``.

    Not yet proved on CircuitPython on this board, so this raises
    ``NotImplementedError`` rather than guess.
    """
    raise NotImplementedError("i2c is not yet proved on CircuitPython on this board")


def led():
    """The STAT LED on GPIO25, driven with ``digitalio``.

    Not yet proved on CircuitPython on this board, so this raises
    ``NotImplementedError`` rather than guess.
    """
    raise NotImplementedError("led is not yet proved on CircuitPython on this board")


def sdcard():
    """The microSD slot on SPI1 (MISO 8, CS 9, SCK 10, MOSI 11), read with ``sdcardio``.

    Not yet proved on CircuitPython on this board, so this raises
    ``NotImplementedError`` rather than guess.
    """
    raise NotImplementedError("sdcard is not yet proved on CircuitPython on this board")
