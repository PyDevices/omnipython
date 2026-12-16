# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""board_peripherals for the Adafruit FunHouse, on CircuitPython.

These roles are listed so an app that asks ``board_config`` for them gets a
clear answer, but none is proved on CircuitPython yet: ``audio_out``,
``humidity``, ``temperature``, ``pressure``, ``light``, ``motion``, ``pixels``.
Each raises ``NotImplementedError`` and its docstring says what CircuitPython
would drive and where. The MicroPython config for the same board has the wiring
they follow.
"""

import sys

import boarddev

PERIPHERALS = frozenset(
    {"audio_out", "humidity", "temperature", "pressure", "light", "motion", "pixels"}
)
STATUS_LIGHT = boarddev.status_light({"kind": "led", "pin": "LED"})

# Audio roles are factories: board_config.<role> is the callable itself.
FACTORY_ROLES = frozenset({"audio_out"})


def load_peripherals(ns):
    boarddev.bind_lazy(ns, sys.modules[__name__])


def audio_out(*args, **kwargs):
    """The speaker on GPIO42, played by a CircuitPython player on that pin (``audiopwmio``).

    Not yet proved on CircuitPython on this board, so this raises
    ``NotImplementedError`` rather than guess.
    """
    raise NotImplementedError("audio_out is not yet proved on CircuitPython on this board")


def humidity():
    """Relative humidity from the AHT20 at 0x38 on the board I2C, through its driver.

    Not yet proved on CircuitPython on this board, so this raises
    ``NotImplementedError`` rather than guess.
    """
    raise NotImplementedError("humidity is not yet proved on CircuitPython on this board")


def temperature():
    """Temperature from the AHT20 at 0x38 on the board I2C, through its driver.

    Not yet proved on CircuitPython on this board, so this raises
    ``NotImplementedError`` rather than guess.
    """
    raise NotImplementedError("temperature is not yet proved on CircuitPython on this board")


def pressure():
    """Air pressure from the DPS310 at 0x77 on the board I2C, through its driver.

    Not yet proved on CircuitPython on this board, so this raises
    ``NotImplementedError`` rather than guess.
    """
    raise NotImplementedError("pressure is not yet proved on CircuitPython on this board")


def light():
    """The ambient light sensor, read with ``analogio`` on GPIO18.

    Not yet proved on CircuitPython on this board, so this raises
    ``NotImplementedError`` rather than guess.
    """
    raise NotImplementedError("light is not yet proved on CircuitPython on this board")


def motion():
    """The PIR motion sensor, read with ``digitalio`` on GPIO16.

    Not yet proved on CircuitPython on this board, so this raises
    ``NotImplementedError`` rather than guess.
    """
    raise NotImplementedError("motion is not yet proved on CircuitPython on this board")


def pixels():
    """The five DotStar (APA102) LEDs, clock GPIO15 and data GPIO14, through a DotStar driver.

    Not yet proved on CircuitPython on this board, so this raises
    ``NotImplementedError`` rather than guess.
    """
    raise NotImplementedError("pixels is not yet proved on CircuitPython on this board")
