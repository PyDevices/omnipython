# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""board_peripherals for the Adafruit Feather RP2040 with RGB Matrix FeatherWing, on CircuitPython.

These roles are listed so an app that asks ``board_config`` for them gets a
clear answer, but none is proved on CircuitPython yet: ``i2c``. Each raises
``NotImplementedError`` and its docstring says what CircuitPython would drive
and where. The MicroPython config for the same board has the wiring they
follow.
"""

import sys

import boarddev

PERIPHERALS = frozenset(
    {"i2c"}
)
STATUS_LIGHT = boarddev.status_light({"kind": "neopixel", "pin": "NEOPIXEL"})


def load_peripherals(ns):
    boarddev.bind_lazy(ns, sys.modules[__name__])


def i2c():
    """The STEMMA QT I2C (SDA GPIO2, SCL GPIO3), as ``board.I2C()``.

    Not yet proved on CircuitPython on this board, so this raises
    ``NotImplementedError`` rather than guess.
    """
    raise NotImplementedError("i2c is not yet proved on CircuitPython on this board")
