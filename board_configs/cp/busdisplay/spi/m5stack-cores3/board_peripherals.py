# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""board_peripherals for the M5Stack CoreS3, on CircuitPython.

These roles are listed so an app that asks ``board_config`` for them gets a
clear answer, but none is proved on CircuitPython yet: ``accelerometer``,
``gyroscope``, ``audio_out``, ``audio_in``, ``audio_power``, ``camera``,
``sdcard``. Each raises ``NotImplementedError`` and its docstring says what
CircuitPython would drive and where. The MicroPython config for the same board
has the wiring they follow.

``i2c`` is the bus ``board_config`` opens for touch (``board.I2C()``), so it is
listed here but built there, and it answers wherever touch does.
"""

import sys

import boarddev

PERIPHERALS = frozenset(
    {"i2c", "accelerometer", "gyroscope", "audio_out", "audio_in", "audio_power", "camera", "sdcard"}
)

# Audio roles are factories: board_config.<role> is the callable itself.
FACTORY_ROLES = frozenset({"audio_out", "audio_in", "audio_power"})


def load_peripherals(ns):
    boarddev.bind_lazy(ns, sys.modules[__name__])


def accelerometer():
    """The BMI270 accelerometer at 0x69 on the internal I2C (SDA 12, SCL 11), through the BMI270 driver over an ``_I2CMem`` wrapper.

    Not yet proved on CircuitPython on this board, so this raises
    ``NotImplementedError`` rather than guess.
    """
    raise NotImplementedError("accelerometer is not yet proved on CircuitPython on this board")


def gyroscope():
    """The BMI270 gyroscope, the same chip and instance as ``accelerometer``.

    Not yet proved on CircuitPython on this board, so this raises
    ``NotImplementedError`` rather than guess.
    """
    raise NotImplementedError("gyroscope is not yet proved on CircuitPython on this board")


def audio_out(*args, **kwargs):
    """The AW88298 speaker amplifier through ``audiobusio.I2SOut`` (BCLK 34, LRCK 33, DOUT 13, no MCLK); the AW9523 expander switches the speaker path on.

    Not yet proved on CircuitPython on this board, so this raises
    ``NotImplementedError`` rather than guess.
    """
    raise NotImplementedError("audio_out is not yet proved on CircuitPython on this board")


def audio_in(*args, **kwargs):
    """The two microphones through the ES7210 ADC, set up over I2C, as ``audioi2sin.I2SIn`` (DIN 14).

    Not yet proved on CircuitPython on this board, so this raises
    ``NotImplementedError`` rather than guess.
    """
    raise NotImplementedError("audio_in is not yet proved on CircuitPython on this board")


def audio_power(enable=True, *, volume=None):
    """Bring the AW88298 amplifier up or down over I2C without opening I2S.

    Not yet proved on CircuitPython on this board, so this raises
    ``NotImplementedError`` rather than guess.
    """
    raise NotImplementedError("audio_power is not yet proved on CircuitPython on this board")


def camera(**kwargs):
    """The GC0308 camera.

    Not yet proved on CircuitPython on this board, so this raises
    ``NotImplementedError`` rather than guess.
    """
    raise NotImplementedError("camera needs a CircuitPython camera module for the GC0308, and the firmware has none for this board")


def sdcard():
    """The microSD slot, read with ``sdcardio`` on the SPI bus it shares with the display.

    Not yet proved on CircuitPython on this board, so this raises
    ``NotImplementedError`` rather than guess.
    """
    raise NotImplementedError("sdcard is not yet proved on CircuitPython on this board")
