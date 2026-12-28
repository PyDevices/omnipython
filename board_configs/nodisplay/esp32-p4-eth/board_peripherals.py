# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Use the Waveshare ESP32-P4-ETH peripherals on MicroPython.

Install this headless config with the ESP32-P4-WIFI6-DEV-KIT firmware.
Home and appdev apps can use a browser display over Ethernet. Roles in
PERIPHERALS are lazy, so hardware is opened only when asked for.

From the board schematic:

- 100 Mbit Ethernet uses an IP101 PHY at address 1 (MDC 31, MDIO 52,
  reset 51, TX_EN 49, TXD0 34, TXD1 35, CRS_DV 28, RXD0 29, RXD1 30).
  The PHY supplies the 50 MHz RMII clock on GPIO50. The board has a PoE
  module header. The BOOT button shares TXD1 on GPIO35, so this config
  leaves GPIO35 for Ethernet and exposes no boot_button role.
- MicroSD uses SDMMC slot 0 (CLK 43, CMD 44, D0-D3 39-42). GPIO45 gates
  card power through a P-FET, with high turning it off.
- The ES8311 codec is at 0x18 on I2C port 1 (SDA 7, SCL 8). I2S0 uses
  MCLK 13, BCLK 12, LRCK 10, DSDIN 9 and ASDOUT 11. The ES8311 takes the
  onboard analog mic and drives the NS4150B speaker amp (enable GPIO53).
  Audio output goes to the speaker header.
- The 22-pin MIPI-CSI and MIPI-DSI connectors each carry two lanes. The
  camera's SCCB uses I2C 7/8. Reset and backlight have no GPIO assignments.
- The P4's high-speed USB OTG goes to the 4-pin MX1.25 connector J3.
  The Type-C connector goes to a CH343 bridge on UART0 (GPIO37/38).
  Full-speed USB Serial/JTAG (GPIO24/25) is on the header.
- The board has 32 MB of flash, a 32 kHz crystal on GPIO0/1 and a
  Pico-shaped 2x20 header. Free GPIOs are 2-6, 14-23, 26, 27, 32, 33,
  46-48 and 54. The board has no Wi-Fi or Bluetooth radio.

Proven on this board so far, with the Dev Kit config: Ethernet on a static
IPv4 address, microSD write and read-back, and the codec answering at 0x18.
Audio, the camera, DHCP and USB host on J3 are untested.
"""

import boarddev
import sys

# Put the full-speed device on GPIO24 and GPIO25 and leave high-speed USB for host use.
USB_DEVICE_MODE = "full-phy0"

PERIPHERALS = frozenset(
    {
        "audio_out",
        "pcm_out",
        "pcm_in",
        "audio_power",
        "i2c",
        "sdcard",
        "camera",
        "ethernet",
    }
)

# Audio roles are factories: the first board_config access does not construct.
FACTORY_ROLES = frozenset({"audio_out", "pcm_out", "pcm_in", "audio_power"})

_MCLK = 13
_SCLK = 12
_ASDOUT = 11
_LRCK = 10
_DSDIN = 9
_PA_CTRL = 53

_I2C_PORT = 1
_I2C_SCL = 8
_I2C_SDA = 7

from audiodev import (
    AudioCapability,
    AudioFactory,
    AudioFormat,
    AudioSession,
    I2SWire,
    adapt_channels,
    check_latency,
    negotiate,
    pace_output,
    queue_bytes,
)
from audiodev.i2s_audio import I2SPCMInput, I2SPCMOutput

# The codec needs a clock before I2S exists, so PWM bootstraps MCLK on
# GPIO13; once I2S opens it takes mck=Pin(13) from the same PLL as BCLK and
# LRCK and the PWM is released. IDF's I2S MCLK is 256fs; the codec matches.
_RATE = 24000
_FORMAT = AudioFormat(_RATE, 1, 16)
_DEFAULT_VOLUME = 100  # 0 dB: the loudest the ES8311 plays without clipping
_MCLK_FS = 256

# One DAC, one speaker: the ES8311 clocks two slots and plays one, so stereo
# content opens I2S.STEREO and nothing is mixed down.
AUDIO_OUT = AudioCapability(
    _FORMAT,
    rates=None,
    channels=(1, 2),
    native_channels=1,
    bits=(16,),
    # sd_in is the ES8311's ADC output. Publishing it is what lets audio_out
    # and pcm_in run at once on firmware whose audio pump can read the RX
    # half of its own channel: the port opens as one TX/RX pair on one clock.
    wire=I2SWire(
        0, sck=_SCLK, ws=_LRCK, sd=_DSDIN, mck=_MCLK, mck_fs=_MCLK_FS, sd_in=_ASDOUT
    ),
)

# The microphone is the ES8311's ADC on the same I2S port and clocks. With the
# audio pump (audiodev.pump.duplex()), pcm_in reads the RX half of the pump's
# channel, so it records while audio_out plays. Without it, pcm_in is
# machine.I2S, and it and the speaker refuse each other.
AUDIO_IN = AudioCapability(
    _FORMAT,
    rates=None,
    channels=(1,),
    native_channels=1,
    bits=(16,),
    wire=I2SWire(0, sck=_SCLK, ws=_LRCK, sd=_ASDOUT, mck=_MCLK, mck_fs=_MCLK_FS),
)

_IBUF = 20000
_MIN_IBUF = 4096
_SESSION = AudioSession(codec_factory=lambda: _codec(), duplex=False)
_INPUT_SESSION = AudioSession(codec_factory=lambda: _codec(), duplex=False)
_es8311 = None
_pa = None
_mclk = None
_mclk_rate = _RATE
_i2c_own = None


def load_peripherals(ns):
    boarddev.bind_lazy(ns, sys.modules[__name__])


def i2c():
    """The board I2C (SDA 7, SCL 8): codec, camera SCCB and DSI controls.

    Reuses board_config's bus when a display config already opened it, so
    two masters never share these pins: that leaves one of them timing out.
    """
    global _i2c_own

    bc = sys.modules.get("board_config")
    bus = getattr(bc, "i2c", None) if bc is not None else None
    if bus is not None:
        return bus
    if _i2c_own is None:
        from machine import I2C, Pin

        _i2c_own = I2C(_I2C_PORT, scl=Pin(_I2C_SCL), sda=Pin(_I2C_SDA), freq=400_000)
    return _i2c_own


def _pump_clock_running():
    try:
        from audiodev import pump
    except ImportError:
        return False
    return pump.clock_running()


def _duplex_pump():
    """``audiodev.pump`` when this firmware records while it plays, else None."""
    try:
        from audiodev import pump
    except ImportError:
        return None
    return pump if pump.duplex() else None


def _ensure_mclk(multiplier=_MCLK_FS, rate=None):
    """PWM-bootstrap MCLK on GPIO13 until I2S takes the pin.

    Never while the audio pump's channel is running: it already drives GPIO13,
    and a PWM started now would take the pin from it mid-stream.
    """
    global _mclk, _mclk_rate
    from machine import PWM, Pin

    if rate is not None:
        _mclk_rate = int(rate)
    if _pump_clock_running():
        _stop_mclk()
        return None
    freq = _mclk_rate * multiplier
    if _mclk is None:
        _mclk = PWM(Pin(_MCLK), freq=freq, duty_u16=32768)
    else:
        _mclk.freq(freq)
    return _mclk


def _stop_mclk():
    global _mclk
    if _mclk is None:
        return
    try:
        _mclk.deinit()
    except Exception:
        pass
    _mclk = None


class _ES8311Board:
    """The one ES8311, shared by playback and capture.

    Both directions talk to the same chip, so they share one initialised
    driver: a second ES8311() would reset the chip under the first.
    """

    def __init__(self, codec):
        self._codec = codec

    def __getattr__(self, name):
        return getattr(self._codec, name)

    def set_gain(self, value):
        self._codec.set_adc_volume(value)


def _codec():
    global _es8311
    if _es8311 is None:
        from es8311 import ES8311

        _ensure_mclk(_MCLK_FS)
        codec = ES8311(i2c(), mclk_multiplier=_MCLK_FS)
        codec.enable_output(True)
        codec.dac_mute(False)
        codec.set_dac_volume(_DEFAULT_VOLUME)
        _es8311 = _ES8311Board(codec)
    return _es8311


def _i2s(mode, sd_pin, ibuf, fmt):
    from machine import I2S, Pin

    _stop_mclk()
    return I2S(
        0,
        sck=Pin(_SCLK),
        ws=Pin(_LRCK),
        sd=Pin(sd_pin),
        mck=Pin(_MCLK),
        mode=mode,
        bits=fmt.bits,
        format=I2S.STEREO if fmt.channels == 2 else I2S.MONO,
        rate=fmt.rate,
        ibuf=ibuf,
    )


def _refuse_if_held(session, wanted, holder):
    """Refuse to open I2S(0) while the other direction has it.

    Constructing machine.I2S(0) while it is in use doesn't raise on esp32:
    it deinitialises the live instance and hands the same object back in the
    new direction, so the speaker would just go quiet. pcm_out is always
    machine.I2S, so this holds with the audio pump too; audio_out plays
    through the pump and records alongside pcm_in.
    """
    if session._owners:
        raise OSError(
            "I2S(0) is in use by the %s: this board's speaker and microphone "
            "share one I2S port, and pcm_out and machine.I2S take the whole "
            "port, so close the %s before opening the %s. audio_out can play "
            "while pcm_in records, at the recording's rate"
            % (holder, holder, wanted)
        )


def _output_stream(ibuf, fmt):
    from machine import I2S

    _refuse_if_held(_INPUT_SESSION, "speaker", "microphone")
    return _i2s(I2S.TX, _DSDIN, ibuf, fmt)


def _input_stream(ibuf, fmt):
    from machine import I2S

    _refuse_if_held(_SESSION, "microphone", "speaker")
    return _i2s(I2S.RX, _ASDOUT, ibuf, fmt)


def _codec_call(name, value):
    return getattr(_SESSION.get_codec(), name)(value)


def _amp(on):
    global _pa
    from machine import Pin

    if _pa is None:
        _pa = Pin(_PA_CTRL, Pin.OUT, value=0)
    _pa.value(1 if on else 0)


def _output_power(enable, rate):
    if enable:
        _codec_call("enable_output", True)
        _amp(True)
    else:
        _amp(False)
        _codec_call("enable_output", False)


def _pcm_out(format=None, *, latency=None, queue_ms=None):
    """ES8311 speaker and headphone jack: a raw ``PCMOutput``.

    ``format`` is the write() contract; ``None`` is the board default (24 kHz
    mono 16-bit). Headphones in the jack cut the speaker in hardware.
    """
    global _mclk_rate

    check_latency(latency)
    wire, source = negotiate(AUDIO_OUT, format)
    _mclk_rate = wire.rate
    ibuf = queue_bytes(wire, None, queue_ms, default=_IBUF, minimum=_MIN_IBUF)
    device = I2SPCMOutput(
        lambda: _output_stream(ibuf, wire),
        wire,
        session=_SESSION,
        set_hardware_volume=lambda value: _codec_call("set_dac_volume", value),
        set_hardware_mute=lambda value: _codec_call("dac_mute", value),
        power=lambda enable: _output_power(enable, wire.rate),
        wire=AUDIO_OUT.wire,
        audio_power=_audio_power,
    )
    device.set_volume(_DEFAULT_VOLUME)
    if source is not wire:
        from audiodev.accel import best_remix

        device = adapt_channels(device, source, remix=best_remix())
    return pace_output(device, queue_ms=80)


def _pcm_in(format=None, *, latency=None, queue_ms=None):
    """The onboard microphone through the ES8311's ADC: a raw ``PCMInput``.

    Shares I2S(0) and its clocks with playback. On firmware with the audio
    pump, this reads the RX half of the pump's channel, so it records while
    ``audio_out`` plays, in either order, at the rate the speaker is clocked
    at. Without the pump it is ``machine.I2S``: opening it while the speaker
    is open raises OSError, and so does the reverse. ``pcm_out`` is always
    ``machine.I2S``, so it refuses alongside a recording either way.
    """
    global _mclk_rate

    check_latency(latency)
    wire, source = negotiate(AUDIO_IN, format)
    if source is not wire:
        # The wire takes another channel count: open it at its own and mix down
        # (or copy up) to the one asked for.
        from audiodev import adapt_input_channels
        from audiodev.accel import best_remix

        return adapt_input_channels(_pcm_in(wire, latency=latency, queue_ms=queue_ms), source, remix=best_remix())
    _mclk_rate = wire.rate
    ibuf = queue_bytes(wire, latency, queue_ms, default=_IBUF, minimum=_MIN_IBUF)
    pump = _duplex_pump()
    if pump is not None:
        # The ES8311 has one ADC channel; this records the left slot.
        return pump.PumpPCMInput(
            wire,
            wire=AUDIO_OUT.wire,
            ring_bytes=ibuf,
            take="left",
            before_open=lambda: _refuse_if_held(_SESSION, "microphone", "speaker"),
            session=_INPUT_SESSION,
            set_hardware_gain=lambda value: _INPUT_SESSION.get_codec().set_gain(value),
            power=lambda enable: _INPUT_SESSION.get_codec().enable_input(enable),
        )
    return I2SPCMInput(
        lambda: _input_stream(ibuf, wire),
        wire,
        session=_INPUT_SESSION,
        set_hardware_gain=lambda value: _INPUT_SESSION.get_codec().set_gain(value),
        power=lambda enable: _INPUT_SESSION.get_codec().enable_input(enable),
    )


def _audio_out(format=None, *, latency=None, queue_ms=None, **kwargs):
    """ES8311 sample player: ``play(sample, loop=)``/``stop()``/``playing``
    over any audiosample (``synthio.Synthesizer``, ``audiomixer.Mixer``,
    effects), with hardware volume and mute. Requires audiodsp in firmware.
    """
    from audiodev.sample_out import AudioOut

    pump = {}
    for key in ("chunk_ms", "lookahead_chunks", "max_catchup_chunks"):
        if key in kwargs:
            pump[key] = kwargs.pop(key)
    if latency == "low":
        pump.setdefault("chunk_ms", 10)
        pump.setdefault("lookahead_chunks", 4)
    device = _pcm_out(format, latency=latency, queue_ms=queue_ms, **kwargs)
    return AudioOut(device, **pump)


def _audio_power(enable=True, *, volume=None):
    """Bring the codec and amplifier up or down without opening I2S, for a
    consumer that drives the I2S peripheral itself (the C audio pump)."""
    if enable:
        _ensure_mclk(_MCLK_FS)
        _codec_call("enable_output", True)
        _codec_call("dac_mute", False)
        if volume is not None:
            _codec_call("set_dac_volume", int(volume))
        _amp(True)
    else:
        if _pa is not None:
            _amp(False)
        _codec_call("enable_output", False)
        _stop_mclk()
    return enable


pcm_out = AudioFactory(_pcm_out, AUDIO_OUT)
pcm_in = AudioFactory(_pcm_in, AUDIO_IN)
audio_out = AudioFactory(_audio_out, AUDIO_OUT)
audio_power = _audio_power


# SDCard() fails with ESP_ERR_INVALID_ARG (-258) while an earlier card still
# holds the SD slot. deinit() on that earlier card frees it; sdcard() doesn't,
# because the card may be mounted, or shared with a computer, right now.
_SLOT_HELD = (
    "the SD slot is held by a card from an earlier sdcard() or "
    "board_config.sdcard: call deinit() on that one first"
)


def _slot_held(error):
    import errno

    if error.args and error.args[0] == -258:
        return OSError(errno.EBUSY, _SLOT_HELD, error)  # the driver's own error rides along
    return None


def sdcard(width=4):
    """The microSD slot over SDMMC (``machine.SDCard``).

    The P4 routes SDMMC through the GPIO matrix, so the pins are named; a
    bare ``SDCard()`` doesn't find this slot. MicroPython's P4 build powers
    the card from LDO channel 4, which is how this board wires it.

    Args:
        width: 4 data lines, or 1 to use D0 alone. On a slot whose card
            mounts and reads but fails every write in 4-bit mode,
            ``sdcard(width=1)`` writes.
    """
    from machine import SDCard

    try:
        return SDCard(slot=0, width=width, sck=43, cmd=44, data=(39, 40, 41, 42)[:width])
    except OSError as e:
        held = _slot_held(e)
        if held is None:
            raise
        raise held


def camera(**kwargs):
    """Open a camera on the MIPI-CSI connector (untested on this board).

    Any ``cameraio.Camera`` keyword passes straight through. The SCCB bus is
    the board I2C, by port, so cameraio attaches to the bus already open
    rather than opening a second master on the same pins.
    """
    import cameraio

    if not cameraio.available():
        raise NotImplementedError("cameraio is not in this firmware, or this is not an ESP32-P4")
    kwargs.setdefault("sda", _I2C_SDA)
    kwargs.setdefault("scl", _I2C_SCL)
    if "i2c" not in kwargs:
        # Open the board's bus first, so cameraio attaches to it. If the
        # camera opened the port on its own, the next machine.I2C on it (the
        # codec) would find no device until a hard reset.
        i2c()
        kwargs["i2c"] = _I2C_PORT
    try:
        import camera_sensors   # also finds sensors described in Python (an IMX219)
    except ImportError:
        return cameraio.Camera(**kwargs)
    return camera_sensors.open(**kwargs)


def ethernet():
    """The RJ45 port: an IP101 PHY at address 1 on the P4's RMII EMAC.

    The PHY supplies the 50 MHz reference clock on GPIO50.
    """
    import network
    from machine import Pin

    return network.LAN(
        mdc=Pin(31),
        mdio=Pin(52),
        reset=Pin(51),
        phy_addr=1,
        phy_type=network.PHY_IP101,
        ref_clk_mode=Pin.IN,
        ref_clk=Pin(50),
        crs_dv=Pin(28),
        rxd0=Pin(29),
        rxd1=Pin(30),
        tx_en=Pin(49),
        txd0=Pin(34),
        txd1=Pin(35),
    )
