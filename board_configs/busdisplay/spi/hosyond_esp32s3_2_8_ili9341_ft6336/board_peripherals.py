# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Lazy roles for the Hosyond ESP32-S3 2.8" touch display.

Each role is constructed on first use:

    RGB LED           one WS2812 on GPIO42 (``pixels``)
    microSD           SDMMC 4-bit: CLK 38, CMD 40, D0 39, D1 41, D2 48, D3 47
    battery           GPIO9, read as a voltage with a 1:2 divider
    BOOT button       GPIO0, low when pressed
    UART              the TX/RX header, GPIO43 and GPIO44 (``uart``)
    sleep             light or deep sleep, woken by a timer or the BOOT button
    USB device        the native USB port (``usb_device``)
    I2C               SDA 16, SCL 15: touch, audio codec and the header
    speaker, microphone  an ES8311 codec at 0x18 on that I2C bus (I2S MCLK 4,
                      SCLK 5, LRCK 7, data out 8, data in 6). Its DAC drives
                      the speaker connector through an amplifier that GPIO1
                      enables (low = on), and the onboard microphone is its
                      input: ``audio_out``, ``pcm_out`` and ``pcm_in``.

Stock MicroPython's ``machine.I2S`` has no ``mck=``, so there the codec runs
from the bit clock instead of the MCLK pin (``ES8311(bclk_clock=True)``).
Firmware whose I2S takes ``mck=`` drives MCLK on GPIO4 as usual. Playback and
recording share one I2S port: open one at a time, or use ``audio_out`` while
``pcm_in`` records on firmware with the audio pump.

``sdcard`` is ``machine.SDCard``; mount it yourself::

    os.mount(board_config.sdcard, "/sd")
"""

import sys

import boarddev
from audiodev import (
    AudioCapability,
    AudioFactory,
    AudioFormat,
    AudioSession,
    I2SWire,
    LOW_LATENCY_QUEUE_MS,
    adapt_channels,
    check_latency,
    negotiate,
    pace_output,
    queue_bytes,
)
from audiodev.i2s_audio import I2SPCMInput, I2SPCMOutput

PERIPHERALS = frozenset(
    {"pixels", "sdcard", "battery", "boot_button", "i2c", "wlan", "ble", "audio_out", "pcm_out", "pcm_in", "audio_power", "uart", "sleep", "usb_device"}
)

# Audio roles are factories: the first board_config access does not construct.
FACTORY_ROLES = frozenset({"audio_out", "pcm_out", "pcm_in", "audio_power", "sleep"})

WAKE_SOURCES = ("boot",)

_PIXEL = 42
_BAT_ADC = 9
_BOOT = 0

_MCLK = 4
_SCLK = 5
_LRCK = 7
_DSDIN = 8  # the codec's DAC input
_ASDOUT = 6  # the codec's ADC output
_AMP = 1  # speaker amplifier enable, low = on
_MCLK_FS = 256
_IBUF = 20000
_MIN_IBUF = 4096
_PACE_MS = 250
_DEFAULT_VOLUME = 100  # 0 dB: the loudest the ES8311 plays without clipping
_FORMAT = AudioFormat(24000, 1, 16)

AUDIO_OUT = AudioCapability(
    _FORMAT,
    rates=None,
    channels=(1, 2),
    native_channels=1,
    bits=(16,),
    # sd_in lets the audio pump open the port as one TX/RX pair, so pcm_in
    # records while audio_out plays.
    wire=I2SWire(0, sck=_SCLK, ws=_LRCK, sd=_DSDIN, mck=_MCLK, mck_fs=_MCLK_FS, sd_in=_ASDOUT),
)
AUDIO_IN = AudioCapability(
    _FORMAT,
    rates=None,
    channels=(1,),
    native_channels=1,
    bits=(16,),
    wire=I2SWire(0, sck=_SCLK, ws=_LRCK, sd=_ASDOUT, mck=_MCLK, mck_fs=_MCLK_FS),
)

STATUS_LIGHT = boarddev.status_light({"kind": "neopixel", "pin": _PIXEL})


def load_peripherals(ns):
    boarddev.bind_lazy(ns, sys.modules[__name__])


def pixels():
    """The RGB LED as a one-pixel ``neopixel.NeoPixel``."""
    from machine import Pin
    from neopixel import NeoPixel

    return NeoPixel(Pin(_PIXEL), 1)


def sdcard():
    """microSD on the 4-bit SDMMC bus."""
    from machine import SDCard

    return SDCard(slot=1, width=4, sck=38, cmd=40, data=(39, 41, 48, 47))


def battery():
    """LiPo voltage on GPIO9 through a 1:2 divider."""
    from battery_adc import BatteryADC

    return BatteryADC(_BAT_ADC, scale=2.0)


def boot_button():
    """The BOOT button (GPIO0, ``value()`` 0 when pressed)."""
    from machine import Pin

    return Pin(_BOOT, Pin.IN, Pin.PULL_UP)


def i2c():
    """The board I2C bus: touch, audio codec and the header."""
    import board_config as bc

    return bc.i2c


_SESSION = AudioSession(codec_factory=lambda: _codec(), duplex=False)
_INPUT_SESSION = AudioSession(codec_factory=lambda: _codec(), duplex=False)
_es8311 = None
_amp = None
_has_mck = None


def _mck_supported():
    """Whether this firmware's ``machine.I2S`` takes ``mck=``. Stock MicroPython's doesn't."""
    global _has_mck
    if _has_mck is None:
        from machine import I2S, Pin

        try:
            I2S(0, sck=Pin(_SCLK), ws=Pin(_LRCK), sd=Pin(_DSDIN), mck=Pin(_MCLK), mode=I2S.TX, bits=16, format=I2S.MONO, rate=8000, ibuf=2048).deinit()
            _has_mck = True
        except TypeError:
            _has_mck = False
    return _has_mck


def _codec():
    """The one ES8311, shared by playback and recording."""
    global _es8311
    if _es8311 is None:
        from es8311 import ES8311

        _es8311 = ES8311(i2c(), mclk_multiplier=_MCLK_FS, bclk_clock=not _mck_supported())
        _es8311.enable_output(True)
        _es8311.dac_mute(False)
        _es8311.set_dac_volume(_DEFAULT_VOLUME)
    return _es8311


def _set_amp(enable):
    global _amp
    from machine import Pin

    if _amp is None:
        _amp = Pin(_AMP, Pin.OUT, value=1)
    _amp(0 if enable else 1)


def _i2s(mode, sd_pin, ibuf, fmt):
    from machine import I2S, Pin

    kwargs = {"mck": Pin(_MCLK)} if _mck_supported() else {}
    return I2S(
        0,
        sck=Pin(_SCLK),
        ws=Pin(_LRCK),
        sd=Pin(sd_pin),
        mode=mode,
        bits=fmt.bits,
        format=I2S.STEREO if fmt.channels == 2 else I2S.MONO,
        rate=fmt.rate,
        ibuf=ibuf,
        **kwargs,
    )


def _refuse_if_held(session, wanted, holder):
    """On esp32, a second ``I2S(0)`` silently takes the first one over."""
    if session._owners:
        raise OSError(
            "I2S(0) is in use by the %s: the speaker and microphone share one "
            "I2S port, so close the %s before opening the %s" % (holder, holder, wanted)
        )


def _output_stream(ibuf, fmt):
    from machine import I2S

    _refuse_if_held(_INPUT_SESSION, "speaker", "microphone")
    return _i2s(I2S.TX, _DSDIN, ibuf, fmt)


def _input_stream(ibuf, fmt):
    from machine import I2S

    _refuse_if_held(_SESSION, "microphone", "speaker")
    return _i2s(I2S.RX, _ASDOUT, ibuf, fmt)


def _duplex_pump():
    """``audiodev.pump`` when this firmware records while it plays, else None."""
    try:
        from audiodev import pump
    except ImportError:
        return None
    return pump if pump.duplex() else None


def _output_power(enable):
    if enable:
        _codec().enable_output(True)
        _set_amp(True)
    else:
        _set_amp(False)
        _codec().enable_output(False)


def _out_queues(wire, latency, queue_ms):
    """The I2S buffer in bytes and the pacing queue in ms for one request.

    The default keeps room for a 100 ms chunk beside the slack of a paced
    writer; ``latency="low"`` shrinks both together, so the pacing queue
    never outgrows the I2S buffer behind it.
    """
    ibuf = queue_bytes(wire, latency, queue_ms, default=_IBUF, minimum=_MIN_IBUF)
    if queue_ms is not None:
        return ibuf, queue_ms
    return ibuf, LOW_LATENCY_QUEUE_MS if latency == "low" else _PACE_MS


def _pcm_out(format=None, *, latency=None, queue_ms=None):
    """The speaker through the ES8311: a raw ``PCMOutput``, 24 kHz mono 16-bit by default."""
    check_latency(latency)
    wire, source = negotiate(AUDIO_OUT, format)
    ibuf, pace_ms = _out_queues(wire, latency, queue_ms)
    device = I2SPCMOutput(
        lambda: _output_stream(ibuf, wire),
        wire,
        session=_SESSION,
        set_hardware_volume=lambda value: _codec().set_dac_volume(value),
        set_hardware_mute=lambda value: _codec().dac_mute(value),
        power=_output_power,
        wire=AUDIO_OUT.wire,
        audio_power=audio_power,
    )
    device.set_volume(_DEFAULT_VOLUME)
    if source is not wire:
        from audiodev.accel import best_remix

        device = adapt_channels(device, source, remix=best_remix())
    return pace_output(device, queue_ms=pace_ms)


def _pcm_in(format=None, *, latency=None, queue_ms=None):
    """The onboard microphone through the ES8311's ADC: a raw ``PCMInput``.

    With the audio pump this records while ``audio_out`` plays; without it,
    it and the speaker refuse each other.
    """
    check_latency(latency)
    wire, source = negotiate(AUDIO_IN, format)
    if source is not wire:
        from audiodev import adapt_input_channels
        from audiodev.accel import best_remix

        return adapt_input_channels(_pcm_in(wire, latency=latency, queue_ms=queue_ms), source, remix=best_remix())
    ibuf = queue_bytes(wire, latency, queue_ms, default=_IBUF, minimum=_MIN_IBUF)
    gain = lambda value: _codec().set_adc_volume(value)
    power = lambda enable: _codec().enable_input(enable)
    pump = _duplex_pump()
    if pump is not None:
        return pump.PumpPCMInput(
            wire,
            wire=AUDIO_OUT.wire,
            ring_bytes=ibuf,
            take="left",
            before_open=lambda: _refuse_if_held(_SESSION, "microphone", "speaker"),
            session=_INPUT_SESSION,
            set_hardware_gain=gain,
            power=power,
        )
    return I2SPCMInput(
        lambda: _input_stream(ibuf, wire),
        wire,
        session=_INPUT_SESSION,
        set_hardware_gain=gain,
        power=power,
    )


def _audio_out(format=None, **kwargs):
    """``AudioOut`` sample player: ``play(sample, loop=)``, ``stop()``, ``playing``. Requires audiodsp."""
    from audiodev.sample_out import AudioOut

    pump = {}
    for key in ("chunk_ms", "lookahead_chunks", "max_catchup_chunks"):
        if key in kwargs:
            pump[key] = kwargs.pop(key)
    return AudioOut(_pcm_out(format, **kwargs), **pump)


def audio_power(enable=True, *, volume=None):
    """Bring the codec and amplifier up or down without opening I2S."""
    codec = _codec()
    if enable:
        codec.enable_output(True)
        codec.dac_mute(False)
        if volume is not None:
            codec.set_dac_volume(int(volume))
        _set_amp(True)
    else:
        _set_amp(False)
        codec.enable_output(False)
    return enable


pcm_out = AudioFactory(_pcm_out, AUDIO_OUT)
pcm_in = AudioFactory(_pcm_in, AUDIO_IN)
audio_out = AudioFactory(_audio_out, AUDIO_OUT)


def wlan():
    import network

    return network.WLAN(network.STA_IF)


def ble():
    # A bledev adapter (docs/guides/bluetooth-le.md). It also answers every
    # bluetooth.BLE method; without bledev, the raw radio.
    try:
        import bledev.mpble
    except ImportError:
        import bluetooth

        return bluetooth.BLE()
    return bledev.mpble.get()


def uart(baudrate=115200):
    """The header's TX (GPIO43) and RX (GPIO44) as a ``machine.UART``."""
    from machine import UART

    return UART(1, baudrate=baudrate, tx=43, rx=44)


def _sleep(ms=None, *, deep=False, wake=WAKE_SOURCES):
    """Sleep until ``ms`` pass or the BOOT button is pressed.

    Light sleep returns ``"boot"`` or ``"timer"``. Deep sleep restarts the
    board on wake, so it never returns; ``machine.wake_reason()`` says why.
    The native USB serial port drops out of a sleep and may need a replug or
    a USB restart to come back.
    """
    import esp32
    import machine
    from machine import Pin

    for name in wake:
        if name not in WAKE_SOURCES:
            raise ValueError("wake sources are %s" % (WAKE_SOURCES,))
    pin = Pin(_BOOT, Pin.IN, Pin.PULL_UP, hold=False)
    esp32.wake_on_gpio(pins=(), level=False)
    esp32.wake_on_ext0(pin=None, level=esp32.WAKEUP_ALL_LOW)
    try:
        if deep:
            if wake:
                esp32.wake_on_ext0(pin=pin, level=esp32.WAKEUP_ALL_LOW)
            machine.deepsleep(ms) if ms else machine.deepsleep()
        if wake:
            esp32.wake_on_gpio(pins=(pin,), level=False)
        machine.lightsleep(ms) if ms else machine.lightsleep()
    finally:
        esp32.wake_on_gpio(pins=(), level=False)
        esp32.wake_on_ext0(pin=None, level=esp32.WAKEUP_ALL_LOW)
    return "timer" if machine.wake_reason() == machine.TIMER_WAKE else "boot"


sleep = _sleep


def usb_device():
    """``machine.USBDevice``; it needs the ``usb-device`` package for the classes."""
    try:
        import usb.device  # noqa: F401
    except ImportError:
        raise OSError("usb_device needs the usb.device package, which this firmware lacks") from None
    from machine import USBDevice

    return USBDevice()
