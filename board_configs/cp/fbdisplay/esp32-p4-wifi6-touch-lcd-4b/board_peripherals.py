# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""board_peripherals for the Waveshare ESP32-P4-WIFI6-Touch-LCD-4B, on CircuitPython.

The same board as the MicroPython config in fbdisplay/esp32-p4-wifi6-touch-lcd-4b,
whose board_peripherals.py has the wiring. This file exposes what
CircuitPython drives: its own audio objects, as on every CircuitPython board.

``audio_out()`` is ``audiobusio.I2SOut`` into the ES8311 codec (MCLK 13, SCLK
12, LRCK 10, DSDIN 9), after the codec is set up over the board I2C (SCL 8,
SDA 7) and the speaker amplifier (GPIO53) is switched on. I2SOut clocks MCLK
at 256 times the sample rate, the tree the ES8311 driver programs, so any rate
plays.

``audio_in()`` is ``audioi2sin.I2SIn`` on the ES7210's two microphones (ASDOUT
11), on the same I2S clocks as the speaker. So the speaker and the
microphones take turns: deinit one before opening the other. While
``audio_out`` plays a 1200 Hz tone at about -20 dBFS, the microphones hear it
55 to 64 dB above the room.

Importing this file never starts the display, so a headless app can use it
without ``board_config``. When ``board_config`` is imported it takes its I2C
bus from here, so touch and both codecs share one bus object.
"""

import sys

import board
import boarddev

PERIPHERALS = frozenset(
    {"audio_out", "audio_in", "audio_power", "audio_in_power", "i2c", "sdcard", "camera", "boot_button"}
)

# Audio roles are factories: board_config.audio_out is the callable, so the
# I2S pins are claimed only when an app asks for the player.
FACTORY_ROLES = frozenset({"audio_out", "audio_in", "audio_power", "audio_in_power"})

_VOLUME = 50  # the MicroPython config's default speaker level
_MCLK_FS = 256

_i2c = None
_codec = None
_mic = None
_pa = None


def load_peripherals(ns):
    boarddev.bind_lazy(ns, sys.modules[__name__])


class _I2CMem:
    """machine.I2C's register calls over a busio.I2C, for the drivers written
    for MicroPython (ES8311, ES7210)."""

    def __init__(self, bus):
        self._bus = bus

    def _lock(self):
        while not self._bus.try_lock():
            pass

    def writeto_mem(self, addr, reg, buf):
        self._lock()
        try:
            self._bus.writeto(addr, bytes([reg]) + bytes(buf))
        finally:
            self._bus.unlock()

    def readfrom_mem(self, addr, reg, n):
        buf = bytearray(n)
        self.readfrom_mem_into(addr, reg, buf)
        return buf

    def readfrom_mem_into(self, addr, reg, buf):
        self._lock()
        try:
            self._bus.writeto_then_readfrom(addr, bytes([reg]), buf)
        finally:
            self._bus.unlock()


def i2c():
    """The board I2C (SDA 7, SCL 8): touch, both codecs, camera SCCB."""
    global _i2c
    if _i2c is None:
        _i2c = board.I2C()
    return _i2c


def _amp(on):
    global _pa
    if _pa is None:
        import digitalio

        _pa = digitalio.DigitalInOut(board.IO53)
        _pa.switch_to_output(value=False)
    _pa.value = bool(on)


def audio_power(enable=True, *, volume=None):
    """Bring the ES8311 and the speaker amplifier up (or down) without
    opening I2S. ``volume`` is 0 to 100."""
    global _codec
    if enable:
        if _codec is None:
            from es8311 import ES8311

            _codec = ES8311(_I2CMem(i2c()), mclk_multiplier=_MCLK_FS)
        _codec.enable_output(True)
        _codec.set_dac_volume(_VOLUME if volume is None else int(volume))
        _codec.dac_mute(False)
        _amp(True)
    elif _codec is not None:
        _amp(False)
        _codec.enable_output(False)
    return enable


def audio_in_power(enable=True, *, rate=None, gain=None):
    """Bring the ES7210 microphones up (or down) without opening I2S.
    ``gain`` is 0 to 100; ``rate`` is accepted for the MicroPython config's
    call and not needed: the ADC follows MCLK."""
    global _mic
    if enable:
        if _mic is None:
            from es7210 import ES7210

            _mic = ES7210(_I2CMem(i2c()), profile="waveshare_p4")
        _mic.enable_input(True)
        if gain is not None:
            _mic.set_gain(gain)
    elif _mic is not None:
        _mic.enable_input(False)
    return enable


def audio_out(*args, **kwargs):
    """The ES8311's I2S output, codec and amplifier powered. Arguments are
    accepted and ignored: I2SOut plays whatever format each sample carries."""
    import audiobusio

    audio_power(True)
    return audiobusio.I2SOut(board.IO12, board.IO10, board.IO9, main_clock=board.IO13)


def audio_in(sample_rate=16000):
    """The two microphones, through the ES7210, as ``audioi2sin.I2SIn``:
    ``record(buf, n)`` fills a 16-bit ``'h'`` array from the left slot (MIC1).

    It shares the speaker's I2S clocks, so deinit ``audio_out`` before
    recording, and the reverse. The ES7210 sends zeros for its first 96 ms
    after MCLK reaches it, so a recording starts with that much silence.
    """
    import audioi2sin

    audio_in_power(True)
    return audioi2sin.I2SIn(
        board.IO12, board.IO10, board.IO11, main_clock=board.IO13, sample_rate=sample_rate, bit_depth=16, mono=True
    )


def sdcard():
    """The microSD slot over 4-bit SDIO (``sdioio.SDCard``).

    Unproven on this board: on CircuitPython 11.0.0-beta.0 the card opened
    once at 20 MHz and timed out (``SDIO Init Error 0x107``) on every other
    try, at 10, 20, 25 and 40 MHz and after a reset. The MicroPython config
    reads and writes the same card at 40 MHz.
    """
    import sdioio

    return sdioio.SDCard(
        clock=board.IO43,
        command=board.IO44,
        data=[board.IO39, board.IO40, board.IO41, board.IO42],
        frequency=40_000_000,
    )


def camera(**kwargs):
    """MIPI-CSI camera on the camera connector, through cameraif.

    Any ``cameraif.Camera`` keyword passes straight through. The SCCB bus is
    the board I2C, shared rather than opened a second time on the same pins.
    The module sits upside down in this panel, so the picture is flipped and
    mirrored to arrive upright.

    Unproven on CircuitPython: the firmware this was written against has no
    cameraif, so this raises ``NotImplementedError``.
    """
    import cameraif

    if not cameraif.available():
        raise NotImplementedError("cameraif is not in this firmware, or it has no camera sensor driver")
    kwargs.setdefault("sda", 7)
    kwargs.setdefault("scl", 8)
    kwargs.setdefault("i2c", i2c())
    kwargs.setdefault("flip", True)
    kwargs.setdefault("mirror", True)
    return cameraif.Camera(**kwargs)


def boot_button():
    """The BOOT button (GPIO35, ``value`` False when pressed). GPIO35 is also
    the Ethernet PHY's TXD1, so don't use the button and Ethernet together."""
    import digitalio

    button = digitalio.DigitalInOut(board.BOOT)
    button.switch_to_input(pull=digitalio.Pull.UP)
    return button
