# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""board_peripherals for the Adafruit MatrixPortal M4, on CircuitPython.

These roles are listed so an app that asks ``board_config`` for them gets a
clear answer, but none is proved on CircuitPython yet: ``accelerometer``,
``i2c``. Each raises ``NotImplementedError`` and its docstring says what
CircuitPython would drive and where. The MicroPython config for the same board
has the wiring they follow.
"""

import sys

import boarddev

PERIPHERALS = frozenset(
    {"accelerometer", "i2c"}
)
STATUS_LIGHT = boarddev.status_light({"kind": "neopixel", "pin": "NEOPIXEL"})


def load_peripherals(ns):
    boarddev.bind_lazy(ns, sys.modules[__name__])


def accelerometer():
    """The LIS3DH accelerometer on the board I2C (address 0x18 or 0x19), through its driver.

    Not yet proved on CircuitPython on this board, so this raises
    ``NotImplementedError`` rather than guess.
    """
    raise NotImplementedError("accelerometer is not yet proved on CircuitPython on this board")


def i2c():
    """The board I2C (SDA, SCL; the STEMMA QT connector), as ``board.I2C()``.

    Not yet proved on CircuitPython on this board, so this raises
    ``NotImplementedError`` rather than guess.
    """
    raise NotImplementedError("i2c is not yet proved on CircuitPython on this board")
