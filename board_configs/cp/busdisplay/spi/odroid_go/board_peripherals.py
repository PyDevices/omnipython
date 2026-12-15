# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""board_peripherals for the Hardkernel ODROID-GO, on CircuitPython.

These roles are listed so an app that asks ``board_config`` for them gets a
clear answer, but none is proved on CircuitPython yet: ``audio_out``,
``battery``, ``sdcard``. Each raises ``NotImplementedError`` and its docstring
says what CircuitPython would drive and where. The MicroPython config for the
same board has the wiring they follow.
"""

import sys

import boarddev

PERIPHERALS = frozenset(
    {"audio_out", "battery", "sdcard"}
)
STATUS_LIGHT = boarddev.status_light({"kind": "led", "pin": "LED"})

# Audio roles are factories: board_config.<role> is the callable itself.
FACTORY_ROLES = frozenset({"audio_out"})


def load_peripherals(ns):
    boarddev.bind_lazy(ns, sys.modules[__name__])


def audio_out(*args, **kwargs):
    """The speaker on GPIO26, played by a CircuitPython player on that pin (``audiopwmio``).

    Not yet proved on CircuitPython on this board, so this raises
    ``NotImplementedError`` rather than guess.
    """
    raise NotImplementedError("audio_out is not yet proved on CircuitPython on this board")


def battery():
    """The battery voltage, read with ``analogio`` on GPIO36 (the divider halves it, so scale 2).

    Not yet proved on CircuitPython on this board, so this raises
    ``NotImplementedError`` rather than guess.
    """
    raise NotImplementedError("battery is not yet proved on CircuitPython on this board")


def sdcard():
    """The microSD slot, read with ``sdcardio`` (SCK 18, MOSI 23, MISO 19, CS 22).

    Not yet proved on CircuitPython on this board, so this raises
    ``NotImplementedError`` rather than guess.
    """
    raise NotImplementedError("sdcard is not yet proved on CircuitPython on this board")
