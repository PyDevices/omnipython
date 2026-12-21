# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""board_peripherals for a QT Py ESP32 Pico carrying an Adafruit Audio BFF, on CircuitPython.

Headless, like the MicroPython config beside it in board_configs/nodisplay:
there is no display, so there is no board_config.py; an app can import
board_peripherals directly, and Home or any appdev app starts a RemoteDisplay
in a web browser automatically.

``audio_out()`` is CircuitPython's own ``audiobusio.I2SOut`` on the BFF's pins
(BCLK A3, LRCLK A2, DATA A1). The BFF's MAX98357A amplifier takes its clock
from BCLK, so any sample rate plays; it averages left and right in hardware.
Heard working: gallery's audio_arpeggio.py, with an audiodsp
Biquad in the graph.

``audio_power()`` is there for apps that call it before they play, as the
MicroPython config's is: the BFF's MAX98357A has no registers, no volume and
no shutdown pin broken out, so it only reports ``enable`` back.
``boot_button()`` is the Boot button on GPIO0 (``value`` False when pressed).
"""

import audiobusio
import board

import boarddev

PERIPHERALS = frozenset({"audio_out", "audio_power", "boot_button"})
STATUS_LIGHT = boarddev.status_light({"kind": "neopixel", "pin": "NEOPIXEL", "power": "NEOPIXEL_POWER"})

# Audio roles are factories: the caller gets the callable, so I2S is claimed
# only when an app asks for the player.
FACTORY_ROLES = frozenset({"audio_out", "audio_power"})


def audio_out(*args, **kwargs):
    """The BFF's I2S output. Arguments are accepted and ignored: I2SOut plays
    whatever format each sample carries."""
    return audiobusio.I2SOut(board.A3, board.A2, board.A1)


def audio_power(enable=True, *, volume=None):
    """Bring the amplifier up (or down) without opening I2S: here, nothing.
    The MAX98357A is powered whenever the QT Py is and an idle I2S channel is
    silent, so ``enable`` is reported back and ``volume`` is ignored."""
    return enable


def boot_button():
    """The Boot button (GPIO0, ``value`` False when pressed). Holding it
    through a reset starts the bootloader, so read it only after boot."""
    import digitalio
    import microcontroller

    button = digitalio.DigitalInOut(microcontroller.pin.GPIO0)
    button.switch_to_input(pull=digitalio.Pull.UP)
    return button
