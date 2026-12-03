# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""board_peripherals for the M5Stack Tab5, on CircuitPython.

These roles are listed so an app that asks ``board_config`` for them gets a
clear answer, but none is proved on CircuitPython yet: ``audio_out``,
``audio_in``, ``audio_power``, ``camera``, ``sdcard``. Each raises
``NotImplementedError`` and its docstring says what CircuitPython would drive
and where. The MicroPython config for the same board has the wiring they
follow.

``i2c`` is the bus ``board_config`` opens for touch (the panel I2C), so it is
listed here but built there, and it answers wherever touch does.
"""

import sys

import boarddev

PERIPHERALS = frozenset(
    {"i2c", "audio_out", "audio_in", "audio_power", "camera", "sdcard"}
)

# Audio roles are factories: board_config.<role> is the callable itself.
FACTORY_ROLES = frozenset({"audio_out", "audio_in", "audio_power"})


def load_peripherals(ns):
    boarddev.bind_lazy(ns, sys.modules[__name__])


def audio_out(*args, **kwargs):
    """The ES8388 codec through ``audiobusio.I2SOut`` (MCLK 30, BCLK 27, LRCK 29, DOUT 26); the speaker amplifier is behind the PI4IOE expander.

    Not yet proved on CircuitPython on this board, so this raises
    ``NotImplementedError`` rather than guess.
    """
    raise NotImplementedError("audio_out is not yet proved on CircuitPython on this board")


def audio_in(*args, **kwargs):
    """The ES7210 ADC microphones, set up over I2C, as ``audioi2sin.I2SIn`` (MCLK 30, BCLK 27, LRCK 29, DIN 28).

    Not yet proved on CircuitPython on this board, so this raises
    ``NotImplementedError`` rather than guess.
    """
    raise NotImplementedError("audio_in is not yet proved on CircuitPython on this board")


def audio_power(enable=True, *, volume=None):
    """Bring the ES8388 and the speaker amplifier up or down over I2C without opening I2S.

    Not yet proved on CircuitPython on this board, so this raises
    ``NotImplementedError`` rather than guess.
    """
    raise NotImplementedError("audio_power is not yet proved on CircuitPython on this board")


def camera(**kwargs):
    """The MIPI-CSI camera.

    Not yet proved on CircuitPython on this board, so this raises
    ``NotImplementedError`` rather than guess.
    """
    raise NotImplementedError("camera needs a CircuitPython camera module for this board's MIPI-CSI sensor, and the firmware has none")


def sdcard():
    """The microSD slot, read with ``sdioio``.

    Not yet proved on CircuitPython on this board, so this raises
    ``NotImplementedError`` rather than guess.
    """
    raise NotImplementedError("sdcard is not yet proved on CircuitPython on this board")
