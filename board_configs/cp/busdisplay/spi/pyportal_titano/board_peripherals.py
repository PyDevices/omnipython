# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""board_peripherals for the Adafruit PyPortal Titano, on CircuitPython.

These roles are listed so an app that asks ``board_config`` for them gets a
clear answer, but none is proved on CircuitPython yet: ``audio_out``,
``sdcard``. Each raises ``NotImplementedError`` and its docstring says what
CircuitPython would drive and where. The MicroPython config for the same board
has the wiring they follow.

``i2c`` is the bus ``board_config`` opens for touch (``board.I2C()``), so it is
listed here but built there, and it answers wherever touch does.
"""

import sys

import boarddev

PERIPHERALS = frozenset(
    {"i2c", "audio_out", "sdcard"}
)
STATUS_LIGHT = boarddev.status_light({"kind": "neopixel", "pin": "NEOPIXEL"})

# Audio roles are factories: board_config.<role> is the callable itself.
FACTORY_ROLES = frozenset({"audio_out"})


def load_peripherals(ns):
    boarddev.bind_lazy(ns, sys.modules[__name__])


def audio_out(*args, **kwargs):
    """The speaker on the SPEAKER pin, with SPEAKER_ENABLE high, played by a CircuitPython player on that pin.

    Not yet proved on CircuitPython on this board, so this raises
    ``NotImplementedError`` rather than guess.
    """
    raise NotImplementedError("audio_out is not yet proved on CircuitPython on this board")


def sdcard():
    """The microSD slot, read with ``sdcardio`` (SCK 13, MOSI 12, MISO 14, SD_CS).

    Not yet proved on CircuitPython on this board, so this raises
    ``NotImplementedError`` rather than guess.
    """
    raise NotImplementedError("sdcard is not yet proved on CircuitPython on this board")
