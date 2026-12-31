# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Lazy constructors for WT32-SC01 Plus non-UI devices. PERIPHERALS = lazy roles only.

Each role is constructed on first use (pins from the board's datasheet,
Panlee ZX3D50CE02S-USRC-4832):

    sdcard            the microSD slot over SPI (CS 41, MOSI 40, CLK 39, MISO 38)
    speaker           an NS4168 I2S amplifier on the speaker connector (BCLK 36,
                      LRCK 35, DOUT 37): ``audio_out`` and ``pcm_out``. It is an
                      amplifier, not a codec: no I2C, no registers, no MCLK.
    rs485             the RS485 header (RXD 1, TXD 42, RTS 2 as driver enable)
    usb_device        the native USB port, as ``machine.USBDevice``
    sleep             light or deep sleep, waking on a touch or a timer
    wlan, ble         the module's radios

Not on this board: ``boot_button`` (BOOT is GPIO0, which is also the LCD's RS
line, so the display owns it), ``battery``, ``pixels`` and ``led`` (none are
fitted). The backlight (GPIO45) belongs to ``display_drv``, and the extension
header (GPIO 10 to 14 and 21) carries no labelled bus.
"""
import boarddev
import sys

from audiodev import AudioCapability, AudioFactory, AudioFormat, I2SWire, adapt_channels, check_latency, negotiate, pace_output, queue_bytes
from audiodev.i2s_audio import I2SPCMOutput

PERIPHERALS = frozenset({"sdcard", "wlan", "ble", "audio_out", "pcm_out", "rs485", "usb_device", "sleep"})

# The audio roles and sleep are factories: the first board_config access does
# not construct.
FACTORY_ROLES = frozenset({"audio_out", "pcm_out", "sleep"})

_BCLK = 36
_LRCK = 35
_DOUT = 37
_IBUF = 8192
_MIN_IBUF = 4096
_RS485_RX = 1
_RS485_TX = 42
_RS485_DE = 2
_TOUCH_INT = 7

# An NS4168 clocks from BCLK, so the rate is whatever the I2S peripheral is
# asked for.
AUDIO_OUT = AudioCapability(
    AudioFormat(22050, 1, 16),
    rates=None,
    channels=(1, 2),
    native_channels=1,
    bits=(16,),
    wire=I2SWire(0, sck=_BCLK, ws=_LRCK, sd=_DOUT),
)


def load_peripherals(ns):
    boarddev.bind_lazy(ns, sys.modules[__name__])


def sdcard():
    """The microSD slot over SPI (datasheet Tab. 4: CS 41, MOSI 40, CLK 39, MISO 38)."""
    from machine import Pin, SoftSPI

    from sdcard import SDCard

    spi = SoftSPI(baudrate=1_000_000, sck=Pin(39), mosi=Pin(40), miso=Pin(38))
    return SDCard(spi, Pin(41, Pin.OUT, value=1))


def _out_stream(ibuf, fmt):
    from machine import I2S, Pin

    return I2S(
        0,
        sck=Pin(_BCLK),
        ws=Pin(_LRCK),
        sd=Pin(_DOUT),
        mode=I2S.TX,
        bits=fmt.bits,
        format=I2S.STEREO if fmt.channels == 2 else I2S.MONO,
        rate=fmt.rate,
        ibuf=ibuf,
    )


def _pcm_out(format=None, *, latency=None, queue_ms=None):
    """The speaker connector's NS4168 amplifier: a raw, paced ``PCMOutput``."""
    check_latency(latency)
    wire, source = negotiate(AUDIO_OUT, format)
    ibuf = queue_bytes(wire, latency, queue_ms, default=_IBUF, minimum=_MIN_IBUF)
    device = I2SPCMOutput(lambda: _out_stream(ibuf, wire), wire, wire=AUDIO_OUT.wire)
    if source is not wire:
        from audiodev.accel import best_remix

        device = adapt_channels(device, source, remix=best_remix())
    return pace_output(device)


def _audio_out(format=None, **kwargs):
    """``AudioOut`` sample player: ``play(sample, loop=)``, ``stop()``, ``playing``. Requires audiodsp."""
    from audiodev.sample_out import AudioOut

    pump = {}
    for key in ("chunk_ms", "lookahead_chunks", "max_catchup_chunks"):
        if key in kwargs:
            pump[key] = kwargs.pop(key)
    return AudioOut(_pcm_out(format, **kwargs), **pump)


pcm_out = AudioFactory(_pcm_out, AUDIO_OUT)
audio_out = AudioFactory(_audio_out, AUDIO_OUT)


def rs485():
    """The RS485 header at 115200 baud, 8N1. GPIO2 drives the transceiver's direction."""
    from rs485 import RS485

    return RS485(1, tx=_RS485_TX, rx=_RS485_RX, baudrate=115200, de=_RS485_DE)


def usb_device():
    """``machine.USBDevice``; it needs the ``usb-device`` package for the classes."""
    try:
        import usb.device  # noqa: F401
    except ImportError:
        raise OSError("usb_device needs the usb.device package, which this firmware lacks") from None
    from machine import USBDevice

    return USBDevice()


WAKE_SOURCES = ("touch",)


def _sleep(ms=None, *, deep=False, wake=("touch",)):
    """Sleep until ``ms`` pass or one of ``wake`` fires; the names come from
    ``WAKE_SOURCES``:

    * ``"touch"``: a finger on the screen (the FT6336's INT line, GPIO7)

    Light sleep returns ``"touch"`` or ``"timer"``. Deep sleep restarts the
    board on wake, so it never returns; ``machine.wake_reason()`` says why it
    woke. The backlight stays as it is: turn it off first to save power.
    The native USB serial port drops while the chip sleeps, so a REPL on it
    needs a replug or USB reset afterwards.
    """
    import esp32
    import machine
    from machine import Pin

    for name in wake:
        if name not in WAKE_SOURCES:
            raise ValueError("wake sources are %s" % (WAKE_SOURCES,))
    # A sleep leaves the pads held; hold=False lets them go, or the line keeps its old level.
    pin = Pin(_TOUCH_INT, Pin.IN, Pin.PULL_UP, hold=False)
    armed = "touch" in wake
    esp32.wake_on_gpio(pins=(), level=False)
    esp32.wake_on_ext0(pin=None, level=esp32.WAKEUP_ALL_LOW)
    try:
        if deep:
            if armed:
                esp32.wake_on_ext0(pin=pin, level=esp32.WAKEUP_ALL_LOW)
            machine.deepsleep(ms) if ms else machine.deepsleep()
        if armed:
            esp32.wake_on_gpio(pins=(pin,), level=False)
        machine.lightsleep(ms) if ms else machine.lightsleep()
    finally:
        esp32.wake_on_gpio(pins=(), level=False)
        esp32.wake_on_ext0(pin=None, level=esp32.WAKEUP_ALL_LOW)
    return "timer" if machine.wake_reason() == machine.TIMER_WAKE else "touch"


sleep = _sleep


def wlan():
    import network

    return network.WLAN(network.STA_IF)


def ble():
    # A bledev adapter (docs/guides/bluetooth-le.md). It also answers every bluetooth.BLE
    # method, so code written for the raw radio keeps working. Without bledev
    # (or aioble) installed, the raw radio, as before.
    try:
        import bledev.mpble
    except ImportError:
        import bluetooth

        return bluetooth.BLE()
    return bledev.mpble.get()
