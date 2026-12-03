# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""board_peripherals for the LILYGO T-Dongle-S3, on CircuitPython.

These roles are listed so an app that asks ``board_config`` for them gets a
clear answer, but none is proved on CircuitPython yet: ``pixels``. Each raises
``NotImplementedError`` and its docstring says what CircuitPython would drive
and where. The MicroPython config for the same board has the wiring they
follow.
"""

import sys

import boarddev

PERIPHERALS = frozenset(
    {"pixels"}
)


def load_peripherals(ns):
    boarddev.bind_lazy(ns, sys.modules[__name__])


def pixels():
    """The APA102 (DotStar) LED, clock GPIO39 and data GPIO40, through a DotStar driver on those pins.

    Not yet proved on CircuitPython on this board, so this raises
    ``NotImplementedError`` rather than guess.
    """
    raise NotImplementedError("pixels is not yet proved on CircuitPython on this board")
