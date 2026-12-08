# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
# MicroPython USB audio host: a USB speaker or microphone on the host port.
# MIT license; Copyright (c) 2026 Brad Barnett
#
#     import usb.core
#     from usb.host.audio import Speaker
#
#     usb.core.start(classes=("uac",))
#     spk = Speaker(usb.core.find(custom_match=Speaker.match))
#     print(spk.rate, spk.channels, spk.bits)     # what it opened
#     spk.start()
#     spk.write(pcm)                  # little-endian PCM, whole frames
#
# Any class-compliant device, USB Audio 1.0 or 2.0: a headset, a USB DAC, or
# a OmniPython board running usb-device-audio. Its descriptors are read here,
# a stream is chosen (the rate, channels and bits you ask for, or its best
# offer), a 2.0 device's clock is asked its rates, and the samples move over
# isochronous transfers in C, through a ring between your writes and the bus.
# A microphone can also feed audiodsp's pump straight from the bus:
# mic.start(ring) with an audiopump.Ring.
#
# Start the host with classes=("uac",): the controller's FIFO split is fixed
# while it runs, and one set up for video has no room for a speaker's
# periodic OUT packets.
#
# The same devices as audiodev outputs and inputs, to play and record the way
# a board's own codec does:
#
#     from usb.host import audio
#
#     out = audio.audio_out()         # an audiodev.AudioOut on the speaker
#     out.play(synth)                 # a synthio or audiodsp graph
#     mic = audio.pcm_in()            # an audiodev.PCMInput on the microphone
#     n = mic.readinto(buf)
#
# pcm_out() and pcm_in() start the host if it isn't running, wait for a
# device, and take an audiodev.AudioFormat; they need audiodev on the board.
#
# A device's own gain and mute, where it has them:
#
#     mic.volume_range()              # (0.0, 23.8125, 0.1875) in dB, or None
#     mic.volume(20)                  # set it; returns what the device took
#     mic.mute(False)                 # a microphone is unmuted as it starts
import time

import _usbhost
from _usbhost import Ring

try:
    import micropython
except ImportError:  # CPython, where the tests run
    micropython = None

from . import _uac

_SET_CUR = 0x01
_RANGE = 0x02
# Feature unit requests and controls (USB Audio 1.0 5.2.1, 2.0 5.2.1). 1.0
# asks for CUR, MIN, MAX and RES apart; 2.0 asks CUR, and RANGE for the rest.
_GET_CUR, _GET_MIN, _GET_MAX, _GET_RES = 0x81, 0x82, 0x83, 0x84
_MUTE = 0x01
_VOLUME = 0x02
_ENOTSUP = 95
_SAM_FREQ = 0x0100          # SAMPLING_FREQ_CONTROL << 8, both versions
_CTRL_MS = 3000
_MAX_SUBRANGES = 8
_DEFAULT_RING = 8192        # about 43 ms of 48 kHz stereo
_E2BIG = 7                  # the host refused an endpoint too big for its FIFO
_ENOSPC = 28                # the hub in front of a full-speed device has no bus time left
# What the host answers for a stream whose device has gone: ENOENT once the
# stream is torn down, ENODEV while it is going.
_GONE = (2, 19)


def _int16(buf, at):
    v = buf[at] | buf[at + 1] << 8
    return v - 0x10000 if v & 0x8000 else v


_MAX_DECIMATION = 6         # 48 kHz to 8 kHz


def _decimate_py(src, dst, samples, ratio, channels):
    # Each run of *ratio* 16-bit frames in *src* to one in *dst*, averaged
    # per channel; *samples* is how many *dst* gets.
    span = ratio * channels
    k = 0
    for base in range(0, samples // channels * span, span):
        for c in range(channels):
            total = 0
            for j in range(ratio):
                at = 2 * (base + c + j * channels)
                v = src[at] | src[at + 1] << 8
                total += v - 0x10000 if v & 0x8000 else v
            v = total // ratio
            dst[2 * k] = v & 0xFF
            dst[2 * k + 1] = (v >> 8) & 0xFF
            k += 1


_decimate = _decimate_py
try:
    @micropython.viper
    def _decimate_viper(src: ptr16, dst: ptr16, samples: int, ratio: int, channels: int):  # noqa: F821
        # The same, ten times faster: 1.5 ms for 20 ms of 48 kHz on an
        # ESP32-S3, where a 48 to 16 kHz microphone spends it every frame.
        span = ratio * channels
        k = 0
        base = 0
        while k < samples:
            c = 0
            while c < channels:
                total = 0
                i = base + c
                j = 0
                while j < ratio:
                    v = src[i]
                    if v & 0x8000:
                        v -= 0x10000
                    total += v
                    i += channels
                    j += 1
                if total < 0:
                    v = 0 - ((ratio - 1 - total) // ratio)
                else:
                    v = total // ratio
                dst[k] = v & 0xFFFF
                k += 1
                c += 1
            base += span

    _decimate = _decimate_viper
except AttributeError:  # no viper: CPython, CircuitPython
    pass


def _gone(e, what):
    # Name an unplugged device in the error, keeping its errno; anything
    # else goes up as it came.
    code = e.errno if getattr(e, "errno", None) is not None else (e.args[0] if e.args else None)
    if code in _GONE:
        raise OSError(code, "the USB %s was disconnected" % what)
    raise e


def _clock_ranges(dev, control, clock):
    """A 2.0 clock source's RANGE answer, as flat (min, max, res) triplets."""
    buf = bytearray(2 + 12 * _MAX_SUBRANGES)
    n = dev.ctrl_transfer(0xA1, _RANGE, _SAM_FREQ, (clock << 8) | control, buf, _CTRL_MS)
    if n < 2:
        raise OSError("short RANGE answer")
    out = []
    for i in range(min(buf[0] | buf[1] << 8, _MAX_SUBRANGES)):
        at = 2 + 12 * i
        if at + 12 > n:
            break
        for k in range(3):
            out.append(int.from_bytes(buf[at + 4 * k:at + 4 * k + 4], "little"))
    return out


def _streams(dev):
    """The device's streams, a 2.0 stream's rates asked of its clock."""
    out = []
    asked = {}
    at = _uac.STREAM_FIELDS.index("rates")
    for s in _uac.streams(dev.configuration_descriptor()):
        if s.rates or not s.clock:
            out.append(s)
            continue
        key = (s.control, s.clock)
        if key not in asked:
            try:
                asked[key] = _uac.rates_from_ranges(_clock_ranges(dev, s.control, s.clock))
            except OSError:
                asked[key] = ()
        fields = list(s)
        fields[at] = asked[key]
        out.append(_uac.UacStream(*fields))
    return out


class _Stream:
    _direction = None

    @classmethod
    def match(cls, dev):
        """For usb.core.find(custom_match=...): a device with a stream this
        way."""
        return any(s.direction == cls._direction for s in _uac.streams(dev.configuration_descriptor()))

    def __init__(self, dev, *, rate=None, channels=None, bits=None, ring_ms=None):
        """Choose the stream matching what's given (None: the device's best
        offer). ``ring_ms`` sizes the ring between Python and the bus; the
        default is 8 KB, about 43 ms of 48 kHz stereo, which wants a caller
        that services it often."""
        if dev is None:
            raise ValueError("no device")
        self.dev = dev
        self._id = dev._id
        found = _streams(dev)
        s = _uac.choose(found, self._direction, rate, channels, bits)
        self.downmix = False
        #: How many of the device's frames make one of ours: above 1, a
        #: microphone is read at a whole multiple of the rate asked for, and
        #: each run of that many frames is averaged to one as it's read.
        self.decimation = 1
        if s is None and channels == 1 and self._direction == _uac.IN and bits in (None, 16):
            # A stereo-only microphone (a webcam's, often) for a mono
            # consumer: take its 16-bit stereo, and C averages each frame to
            # one sample as the packets land.
            s = _uac.choose(found, self._direction, rate, 2, 16)
            self.downmix = s is not None
        if s is None and rate and self._direction == _uac.IN and bits in (None, 16):
            # A microphone that only offers 44.1 or 48 kHz, for a consumer
            # that wants voice at 16 or 8 kHz: the smallest whole multiple
            # it does offer, mixed down too where only stereo is.
            for ratio in range(2, _MAX_DECIMATION + 1):
                s = _uac.choose(found, self._direction, rate * ratio, channels, 16)
                if s is None and channels == 1:
                    s = _uac.choose(found, self._direction, rate * ratio, 2, 16)
                    self.downmix = s is not None
                if s is not None:
                    self.decimation = ratio
                    break
        if s is None:
            raise ValueError("no %s stream matching rate=%s channels=%s bits=%s; it offers: %s" % (
                self._direction, rate, channels, bits, ", ".join(_uac.describe(x) for x in found)))
        self.stream = s
        self.rate = rate or (max(s.rates) if s.rates else 48000)
        self.channels = 1 if self.downmix else s.channels
        self.bits = s.bits
        self.frame_bytes = self.channels * s.frame_bytes
        self._ring_bytes = _DEFAULT_RING
        if ring_ms:
            self._ring_bytes = max(1, (self.stream_rate * ring_ms + 999) // 1000) * self.frame_bytes
        self._ring = None
        self._open = False
        self._last = (0, 0, 0, 0, 0, 0)
        self._unit = None

    @property
    def stream_rate(self):
        """The rate the device runs at: ``rate``, or a whole multiple of it
        for a microphone read with ``decimation``."""
        return self.rate * self.decimation

    def _set_rate(self):
        # Advisory: a device with one fixed rate may refuse (stall) it.
        s = self.stream
        rate = self.stream_rate
        try:
            if s.clock:     # 2.0: CUR on the clock source, four bytes
                self.dev.ctrl_transfer(0x21, _SET_CUR, _SAM_FREQ, (s.clock << 8) | s.control,
                                       rate.to_bytes(4, "little"), _CTRL_MS)
            else:           # 1.0: an endpoint control, three bytes
                self.dev.ctrl_transfer(0x22, _SET_CUR, _SAM_FREQ, s.endpoint,
                                       rate.to_bytes(3, "little"), _CTRL_MS)
        except OSError:
            pass

    def _park(self):
        # Back to alternate 0, the zero-bandwidth setting, and let go: the
        # device stops streaming and stops reserving the bus.
        itf = self.stream.interface
        try:
            self.dev.set_interface_altsetting(itf, 0)
        except OSError:
            pass
        try:
            self.dev._release(itf)
        except OSError:
            pass

    def _start(self, ring, rate):
        s = self.stream
        try:
            self.dev.set_interface_altsetting(s.interface, s.alt)
        except OSError as e:
            if e.errno == _E2BIG:
                raise OSError(_E2BIG, "endpoint 0x%02x declares %d-byte packets, more than this board's "
                              "USB host can buffer (its sizes are printed above)"
                              % (s.endpoint, s.max_packet & 0x7FF))
            if e.errno == _ENOSPC:
                raise OSError(_ENOSPC, "the high-speed hub in front of this full-speed device has no bus "
                              "time left for this stream; stop another audio stream on that hub, or "
                              "choose a lower rate or fewer channels")
            raise OSError("the interface claim was refused (%s); for a speaker, start the host with "
                          "usb.core.start(classes=(\"uac\",))" % e)
        self._set_rate()
        try:
            if self.downmix:
                _usbhost.host_stream(self._id, s.endpoint, ring, s.max_packet & 0x7FF, rate=rate,
                                   frame=self.frame_bytes, downmix=True)
            else:
                _usbhost.host_stream(self._id, s.endpoint, ring, s.max_packet & 0x7FF, rate=rate,
                                   frame=self.frame_bytes)
        except BaseException:
            self._park()
            raise
        self._ring = ring
        self._open = True

    def start(self):
        if not self._open:
            self._start(Ring(max(self._ring_bytes, 2 * (self.stream.max_packet & 0x7FF))), 0)

    def stop(self):
        if self._open:
            self._last = self.stats()
            _usbhost.host_stream(self._id, self.stream.endpoint, None)
            self._open = False
            self._ring = None
            self._park()

    def capacity(self):
        """The ring's size in bytes; 0 while stopped."""
        return self._ring.stats()[0] if self._open and isinstance(self._ring, Ring) else 0

    def stats(self):
        """(packets, bytes, dropped, starved, errors, empty): ``dropped``
        means Python was late, ``starved`` that the ring was empty when the
        bus asked, ``errors`` bad packets on the bus. After stop(), the
        stream's last."""
        if not self._open:
            return self._last
        st = _usbhost.host_stream_stats(self._id, self.stream.endpoint)
        return tuple(st[:6]) if st else self._last

    # -- the device's own gain and mute -----------------------------------------

    def _feature(self, control):
        """The feature unit, and the channels to ask, for *control*."""
        if self._unit is None:
            self._unit = _uac.feature_unit(self.dev.configuration_descriptor(), self.stream.terminal,
                                           self._direction) or False
        unit = self._unit
        channels = (unit.mute if control == _MUTE else unit.volume) if unit else ()
        if not channels:
            raise OSError(_ENOTSUP, "this USB %s has no %s control" % (
                "microphone" if self._direction == _uac.IN else "speaker",
                "mute" if control == _MUTE else "volume"))
        # The master control where there is one; otherwise every channel.
        return unit, ((0,) if 0 in channels else channels)

    def _get(self, unit, request, control, channel, size, need=None):
        buf = bytearray(size)
        n = self.dev.ctrl_transfer(0xA1, request, (control << 8) | channel, (unit.unit << 8) | unit.control,
                                   buf, _CTRL_MS)
        if n < (size if need is None else need):
            raise OSError("short answer from feature unit %d" % unit.unit)
        return buf

    def _set(self, unit, control, channels, data):
        for ch in channels:
            self.dev.ctrl_transfer(0x21, _SET_CUR, (control << 8) | ch, (unit.unit << 8) | unit.control,
                                   data, _CTRL_MS)

    def _volume_steps(self):
        """(min, max, res) in the device's 1/256 dB steps."""
        unit, channels = self._feature(_VOLUME)
        ch = channels[0]
        if unit.uac2:
            n = 2 + 6 * _MAX_SUBRANGES
            buf = self._get(unit, _RANGE, _VOLUME, ch, n, need=8)    # one subrange at least
            count = max(1, min(buf[0] | buf[1] << 8, _MAX_SUBRANGES))
            lo = _int16(buf, 2)
            hi = _int16(buf, 2 + 6 * (count - 1) + 2)
            return lo, hi, _int16(buf, 6)
        return tuple(_int16(self._get(unit, req, _VOLUME, ch, 2), 0) for req in (_GET_MIN, _GET_MAX, _GET_RES))

    def volume_range(self):
        """``(lowest, highest, step)`` in dB that ``volume()`` takes, or
        None when the device has no volume control here."""
        try:
            lo, hi, res = self._volume_steps()
        except OSError as e:
            if e.errno == _ENOTSUP:
                return None
            raise
        return lo / 256, hi / 256, res / 256

    def volume(self, db=None):
        """The device's own gain in dB, set to *db* first if given.

        *db* is brought inside `volume_range` and onto its steps. Returns
        what the device then reads back, which may differ by a step.

        Raises:
            OSError: ``EOPNOTSUPP`` when the device has no volume control
                on this stream's path.
        """
        unit, channels = self._feature(_VOLUME)
        cur = _GET_CUR if not unit.uac2 else _SET_CUR
        if db is not None:
            lo, hi, res = self._volume_steps()
            want = min(max(round(db * 256), lo), hi)
            if res > 0:
                want = lo + (want - lo) // res * res
            self._set(unit, _VOLUME, channels, (want & 0xFFFF).to_bytes(2, "little"))
        return _int16(self._get(unit, cur, _VOLUME, channels[0], 2), 0) / 256

    def mute(self, on=None):
        """Whether the device mutes this stream, set to *on* first if given.

        Raises:
            OSError: ``EOPNOTSUPP`` when the device has no mute control on
                this stream's path.
        """
        unit, channels = self._feature(_MUTE)
        if on is not None:
            self._set(unit, _MUTE, channels, b"\x01" if on else b"\x00")
        return bool(self._get(unit, _GET_CUR if not unit.uac2 else _SET_CUR, _MUTE, channels[0], 1)[0])

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *exc):
        self.stop()


class Speaker(_Stream):
    """A USB speaker, headset or DAC: PCM written here plays."""

    _direction = _uac.OUT

    def start(self):
        if not self._open:
            self._start(Ring(max(self._ring_bytes, 2 * (self.stream.max_packet & 0x7FF))), self.rate)

    def write(self, buf):
        """Queue PCM; returns the bytes taken, whole frames, maybe fewer
        than given when the ring is full."""
        try:
            return _usbhost.host_stream_write(self._id, self.stream.endpoint, buf)
        except OSError as e:
            _gone(e, "speaker")

    def space(self):
        """Bytes a write can take right now. Both raise ``OSError``, with
        the host's errno, once the speaker is unplugged."""
        try:
            return _usbhost.host_stream_space(self._id, self.stream.endpoint)
        except OSError as e:
            _gone(e, "speaker")

    def queued(self):
        """Bytes written and not yet sent."""
        return self._ring.any() if self._open else 0

    def c_sink(self):
        """The playing stream as a C sink (pcm_c_sink.h), by value: for
        another native module to write PCM from its own task, the
        interpreter out of the path. Starts the stream if it isn't running.
        The sink dies when the stream stops; ask again after a restart."""
        self.start()
        return _usbhost.host_stream_c_sink(self._id, self.stream.endpoint, self.channels, self.bits)


class Microphone(_Stream):
    """A USB microphone or audio interface input: PCM read here.

    ``channels=1`` on a microphone that only offers two (16-bit) gives one
    anyway: each frame arrives as the mean of its two samples, and
    ``downmix`` is True.

    A microphone that arrives muted is unmuted as it starts. Its gain stays
    where the device keeps it: ``volume()`` sets it.

    A rate the microphone doesn't offer is read at a whole multiple of it
    that it does, up to six times, and each run of frames is averaged to
    one: 16 kHz from a 48 kHz-only microphone, with ``decimation`` 3. The
    average is a plain one, which suits voice; a 44.1 kHz-only microphone
    has no whole multiple of 16 kHz and still raises."""

    _direction = _uac.IN
    _scratch = None

    def start(self, ring=None):
        """Start recording. ``ring``, an audiodsp ``audiopump.Ring`` (16-bit,
        at this stream's rate and channels), takes the samples straight from
        the bus for the pump to play; read() then has nothing."""
        if not self._open:
            if ring is None:
                ring = Ring(max(self._ring_bytes, 2 * (self.stream.max_packet & 0x7FF)))
            elif self.bits != 16:
                raise ValueError("an audiopump.Ring takes 16-bit audio; this stream is %d-bit" % self.bits)
            elif self.decimation > 1:
                raise ValueError("an audiopump.Ring takes the microphone's own rate, %d Hz" % self.stream_rate)
            self._unmute()
            self._start(ring, 0)

    def _unmute(self):
        # Some microphones arrive muted, and record silence until asked;
        # nobody starts one to hear nothing. One with no mute control, or
        # that refuses the request, records as it is.
        try:
            if self.mute():
                self.mute(False)
        except OSError:
            pass

    def read(self, buf):
        """Recorded PCM into buf; returns the bytes read, 0 when none yet."""
        r = self._ring
        if not self._open or not isinstance(r, Ring):
            return 0
        if self.decimation == 1:
            n = min(len(buf), r.any())
            n -= n % self.frame_bytes
            return r.readinto(buf, n) if n else 0
        run = self.frame_bytes * self.decimation
        frames = min(len(buf) // self.frame_bytes, r.any() // run)
        if not frames:
            return 0
        need = frames * run
        if self._scratch is None or len(self._scratch) < need:
            self._scratch = bytearray(need)
        r.readinto(self._scratch, need)
        _decimate(self._scratch, buf, frames * self.channels, self.decimation, self.channels)
        return frames * self.frame_bytes

    def queued(self):
        """Bytes recorded and not yet read, at the rate read."""
        r = self._ring
        if not self._open or not isinstance(r, Ring):
            return 0
        return r.any() // (self.frame_bytes * self.decimation) * self.frame_bytes


_WAIT_MS = 3000             # how long pcm_out() and pcm_in() wait for a device
_PCM_RING_MS = 250          # more than audiodev.AudioOut queues ahead


def _device(cls, dev, wait_ms, full_speed):
    import usb.core

    if dev is not None:
        return dev
    if not usb.core.running():
        usb.core.start(full_speed=full_speed, classes=("uac",))
    deadline = time.ticks_add(time.ticks_ms(), wait_ms)
    while True:
        dev = usb.core.find(custom_match=cls.match)
        if dev is not None or time.ticks_diff(deadline, time.ticks_ms()) <= 0:
            break
        time.sleep_ms(100)
    if dev is None:
        raise OSError(19, "no USB %s on the host port" % ("speaker" if cls is Speaker else "microphone"))
    return dev


def _format(format, cls=None, dev=None):
    """The stream to ask *cls* for on *dev*: *format*'s, or with none, the
    device's best offer at 16 bits where it has one. audiodev's formats
    are 8, 16 or 32 bits, and a 24-bit best offer (common on USB headsets
    and hubs, beside a 16-bit one) would open a stream audiodev can't
    describe."""
    if format is not None:
        return {"rate": format.rate, "channels": format.channels, "bits": format.bits}
    if dev is not None and any(s.direction == cls._direction and s.bits == 16 for s in _streams(dev)):
        return {"bits": 16}
    return {}


def pcm_out(format=None, *, dev=None, ring_ms=_PCM_RING_MS, wait_ms=_WAIT_MS, full_speed=False,
            **kwargs):
    """A USB speaker on the host port as an audiodev ``PCMOutput``.

    ``format`` (an ``audiodev.AudioFormat``) picks the stream; None takes
    the device's best offer at 16 bits where it has a 16-bit stream, and
    the output's ``format`` says what that was.
    ``dev`` is a ``usb.core`` device; None finds the first speaker, starting
    the host for audio (``full_speed`` as for ``usb.core.start()``) if it
    isn't running, and waits up to ``wait_ms`` for one to arrive.
    ``ring_ms`` sizes the ring as for ``Speaker``; the default, 250 ms,
    holds more than ``AudioOut`` queues ahead. Other keywords go to
    ``PCMOutput``."""
    from . import _pcm

    dev = _device(Speaker, dev, wait_ms, full_speed)
    spk = Speaker(dev, ring_ms=ring_ms, **_format(format, Speaker, dev))
    return _pcm.SpeakerOutput(spk, **kwargs)


def pcm_in(format=None, *, dev=None, ring_ms=_PCM_RING_MS, wait_ms=_WAIT_MS, full_speed=False,
           **kwargs):
    """A USB microphone on the host port as an audiodev ``PCMInput``.

    As ``pcm_out``. A mono ``format`` on a stereo-only microphone (a
    webcam's, often) is mixed down as the packets land."""
    from . import _pcm

    dev = _device(Microphone, dev, wait_ms, full_speed)
    mic = Microphone(dev, ring_ms=ring_ms, **_format(format, Microphone, dev))
    return _pcm.MicrophoneInput(mic, **kwargs)


_CHUNK_MS = 40               # what audio_out() renders per pull
# What audio_out() keeps queued for each latency profile. "buffered" outlasts
# a collection on an 8 MB PSRAM heap; the default suits an instrument.
_LOOKAHEAD_MS = {None: 80, "low": 80, "buffered": 300}


def audio_out(format=None, *, latency=None, pump=True, **kwargs):
    """``pcm_out()`` wrapped in an ``audiodev.AudioOut``, the player a
    board's ``audio_out`` role returns: ``play()``, ``stop()``, ``playing``.
    Call its ``service()`` often, or ``attach()`` it to an app.

    Where the firmware's audio pump can write to a USB speaker, it does: the
    graph is rendered and sent off the interpreter thread, with about 10 ms
    queued, and ``latency`` and the chunk keywords below don't apply. The
    graph must be 16-bit at the speaker's rate and channel count;
    otherwise, or with ``pump=False``, or on a firmware without that pump,
    the graph is pulled on the interpreter thread as follows.

    The default, and ``latency="low"``, keep 80 ms of sound queued, so a
    note sounds soon after it's struck. Nothing is pulled while the
    interpreter collects garbage, and on a board with an 8 MB PSRAM heap a
    collection takes 260 to 300 ms, so the speaker runs dry through one.
    ``latency="buffered"`` keeps 300 ms queued, which carries it through.
    ``chunk_ms``, ``lookahead_chunks`` and ``max_catchup_chunks`` go to
    ``AudioOut`` and override the profile, and the ring is sized to hold the
    lookahead and the catch-up. Other keywords go to ``pcm_out()``."""
    from audiodev import check_latency
    from audiodev.sample_out import AudioOut

    check_latency(latency)
    chunk_ms = kwargs.pop("chunk_ms", _CHUNK_MS)
    lookahead_chunks = kwargs.pop("lookahead_chunks", max(1, -(-_LOOKAHEAD_MS[latency] // chunk_ms)))
    max_catchup_chunks = kwargs.pop("max_catchup_chunks", 5)
    kwargs.setdefault("ring_ms", max(_PCM_RING_MS, chunk_ms * (lookahead_chunks + max_catchup_chunks + 2)))
    return AudioOut(pcm_out(format, **kwargs), pump=pump, chunk_ms=chunk_ms,
                    lookahead_chunks=lookahead_chunks, max_catchup_chunks=max_catchup_chunks)
