# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""board_peripherals for the LilyGO T-Display-S3, on CircuitPython.

``battery`` is listed so an app that asks ``board_config`` for it gets a
clear answer, but it is not proved on CircuitPython yet and raises
``NotImplementedError``. The MicroPython config for the same board has the
wiring it follows.
"""

import sys

import boarddev

PERIPHERALS = frozenset({"battery"})


def load_peripherals(ns):
    boarddev.bind_lazy(ns, sys.modules[__name__])


def battery():
    """The battery divider on GPIO4 (``board.BATTERY``; half the battery's
    voltage reaches the pin), through ``analogio`` as
    ``battery_adc.BatteryADC(board.BATTERY, scale=2.0)``."""
    raise NotImplementedError("battery is not yet proved on CircuitPython on this board")
