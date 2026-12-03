# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""board_peripherals for the Adafruit 3.5" TFT FeatherWing (HX8357D), on CircuitPython.

``i2c`` is the host Feather's own I2C bus (``board.I2C()``: its SDA and SCL
pins and STEMMA QT connector). The wing's touch controller is on SPI, so
nothing on the wing uses it.
"""

import sys

import boarddev

PERIPHERALS = frozenset({"i2c"})


def load_peripherals(ns):
    boarddev.bind_lazy(ns, sys.modules[__name__])


def i2c():
    """The Feather's I2C bus, ``board.I2C()``.

    CircuitPython checks for pull-up resistors when it opens the bus, and a
    Feather with none of its own (the FeatherS3 is one) has them only once an
    I2C device is plugged in: until then this raises ``RuntimeError: No pull
    up found on SDA or SCL``. Unproven with a device on the bus: on a bare
    FeatherS3 under CircuitPython 11.0.0-beta.0 it raised that error.
    """
    import board

    return board.I2C()
