# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""board_peripherals for the Adafruit PyGamer, on CircuitPython.

These roles are listed so an app that asks ``board_config`` for them gets a
clear answer, but none is proved on CircuitPython yet: ``accelerometer``,
``audio_out``, ``battery``, ``i2c``, ``pixels``, ``sdcard``. Each raises
``NotImplementedError`` and its docstring says what CircuitPython would drive
and where. The MicroPython config for the same board has the wiring they
follow.
"""

import sys

import boarddev

PERIPHERALS = frozenset(
    {"accelerometer", "audio_out", "battery", "i2c", "pixels", "sdcard"}
)
STATUS_LIGHT = boarddev.status_light({"kind": "neopixel", "pin": "NEOPIXEL"})

# Audio roles are factories: board_config.<role> is the callable itself.
FACTORY_ROLES = frozenset({"audio_out"})


def load_peripherals(ns):
    boarddev.bind_lazy(ns, sys.modules[__name__])


def accelerometer():
    """The LIS3DH accelerometer on the board I2C (address 0x18 or 0x19), through its driver.

    Not yet proved on CircuitPython on this board, so this raises
    ``NotImplementedError`` rather than guess.
    """
    raise NotImplementedError("accelerometer is not yet proved on CircuitPython on this board")


def audio_out(*args, **kwargs):
    """The speaker on the SPEAKER pin, with SPEAKER_ENABLE high, played through ``audioio.AudioOut`` where the pin is a DAC.

    Not yet proved on CircuitPython on this board, so this raises
    ``NotImplementedError`` rather than guess.
    """
    raise NotImplementedError("audio_out is not yet proved on CircuitPython on this board")


def battery():
    """The battery voltage, read with ``analogio`` on the BATTERY pin (the divider halves it, so scale 2).

    Not yet proved on CircuitPython on this board, so this raises
    ``NotImplementedError`` rather than guess.
    """
    raise NotImplementedError("battery is not yet proved on CircuitPython on this board")


def i2c():
    """The board I2C (SDA, SCL; the STEMMA QT connector), as ``board.I2C()``.

    Not yet proved on CircuitPython on this board, so this raises
    ``NotImplementedError`` rather than guess.
    """
    raise NotImplementedError("i2c is not yet proved on CircuitPython on this board")


def pixels():
    """The five NeoPixels on the NEOPIXEL pin, through ``neopixel``.

    Not yet proved on CircuitPython on this board, so this raises
    ``NotImplementedError`` rather than guess.
    """
    raise NotImplementedError("pixels is not yet proved on CircuitPython on this board")


def sdcard():
    """The microSD slot, read with ``sdcardio`` (SCK 13, MOSI 11, MISO 12, SD_CS).

    Not yet proved on CircuitPython on this board, so this raises
    ``NotImplementedError`` rather than guess.
    """
    raise NotImplementedError("sdcard is not yet proved on CircuitPython on this board")
