# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""board_peripherals for the LILYGO T-Display-S3 Pro, on CircuitPython.

These roles are listed so an app that asks ``board_config`` for them gets a
clear answer, but none is proved on CircuitPython yet: ``battery``, ``sdcard``.
Each raises ``NotImplementedError`` and its docstring says what CircuitPython
would drive and where. The MicroPython config for the same board has the wiring
they follow.
"""

import sys

import boarddev

PERIPHERALS = frozenset(
    {"battery", "sdcard"}
)
STATUS_LIGHT = boarddev.status_light({"kind": "led", "pin": "GP38"})


def load_peripherals(ns):
    boarddev.bind_lazy(ns, sys.modules[__name__])


def battery():
    """The battery voltage, read with ``analogio`` on GPIO4 (the divider halves it, so scale 2).

    Not yet proved on CircuitPython on this board, so this raises
    ``NotImplementedError`` rather than guess.
    """
    raise NotImplementedError("battery is not yet proved on CircuitPython on this board")


def sdcard():
    """The microSD slot, read with ``sdcardio`` on the SPI bus it shares (SCK 18, MOSI 17, MISO 8, CS 12).

    Not yet proved on CircuitPython on this board, so this raises
    ``NotImplementedError`` rather than guess.
    """
    raise NotImplementedError("sdcard is not yet proved on CircuitPython on this board")
