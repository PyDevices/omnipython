# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""board_peripherals for the LilyGO T-Embed (ESP32-S3), on CircuitPython.

These roles are listed so an app that asks ``board_config`` for them gets a
clear answer, but none is proved on CircuitPython yet: ``audio_out``,
``audio_in``, ``audio_power``, ``audio_in_power``, ``battery``, ``i2c``,
``pixels`` and ``sdcard``. Each raises ``NotImplementedError`` and its
docstring says what CircuitPython would drive and where. Every one of these
parts sits on the peripheral rail that GPIO46 switches on. The MicroPython
config for the same board has the wiring they follow.
"""

import sys

import boarddev

PERIPHERALS = frozenset(
    {"audio_out", "audio_in", "audio_power", "audio_in_power", "battery", "i2c", "pixels", "sdcard"}
)

# Audio roles are factories: board_config.<role> is the callable itself.
FACTORY_ROLES = frozenset({"audio_out", "audio_in", "audio_power", "audio_in_power"})


def load_peripherals(ns):
    boarddev.bind_lazy(ns, sys.modules[__name__])


def _unproven(role):
    return NotImplementedError(role + " is not yet proved on CircuitPython on this board")


def audio_out(*args, **kwargs):
    """The MAX98357A amplifier as ``audiobusio.I2SOut`` (BCLK 7, LRCK 5,
    DATA 6)."""
    raise _unproven("audio_out")


def audio_in(sample_rate=16000):
    """The ES7210's microphones as ``audioi2sin.I2SIn`` (MCLK 48, BCLK 47,
    LRCK 21, DIN 14), after ``es7210.py`` sets the chip up over the board
    I2C."""
    raise _unproven("audio_in")


def audio_power(enable=True, *, volume=None):
    """The amplifier's power: it is on the GPIO46 rail and has no registers
    or volume."""
    raise _unproven("audio_power")


def audio_in_power(enable=True, *, rate=None, gain=None):
    """The ES7210 brought up (or down) over the board I2C (SDA 18, SCL 8)
    without opening I2S."""
    raise _unproven("audio_in_power")


def battery():
    """The battery divider on GPIO4 (scale 2) through ``analogio``, as
    ``battery_adc.BatteryADC``."""
    raise _unproven("battery")


def i2c():
    """The Qwiic connector's I2C (SDA 43, SCL 44) as ``busio.I2C``."""
    raise _unproven("i2c")


def pixels():
    """The ring of seven APA102 LEDs (clock 45, data 42), through a DotStar
    driver over ``busio.SPI``."""
    raise _unproven("pixels")


def sdcard():
    """The microSD slot over SPI (SCK 40, MOSI 41, MISO 38, CS 39), as
    ``sdcardio.SDCard``."""
    raise _unproven("sdcard")
