# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
# MicroPython USB audio host: a USB speaker or microphone on the host port.
# MIT license; Copyright (c) 2026 Brad Barnett
#
#     import usb.core
#     from usbdev.host.audio import Speaker
#
#     usb.core.start(classes=("uac",))
#     spk = Speaker(usb.core.find(custom_match=Speaker.match))
#     print(spk.rate, spk.channels, spk.bits)     # what it opened
#     spk.start()
#     spk.write(pcm)                  # little-endian PCM, whole frames
#
# Any class-compliant device, USB Audio 1.0 or 2.0: a headset, a USB DAC, or
# a OmniPython board running usbdev-device-audio. Its descriptors are read here,
# a stream is chosen (the rate, channels and bits you ask for, or its best
# offer), a 2.0 device's clock is asked its rates, and the samples move over
# isochronous transfers in C, through a ring between your writes and the bus.
# A microphone can also feed the audio pump straight from the bus.
# Pass an audiodev.pump.Ring to mic.start(ring).
#
# Start the host with classes=("uac",): the controller's FIFO split is fixed
# while it runs, and one set up for video has no room for a speaker's
# periodic OUT packets.
#
# The same devices as audiodev outputs and inputs, to play and record the way
# a board's own codec does:
#
#     from usbdev.host import audio
#
#     out = audio.audio_out()         # an audiodev.AudioOut on the speaker
#     out.play(synth)                 # a synthio or audiodsp graph
#     mic = audio.pcm_in()            # an audiodev.PCMInput on the microphone
#     n = mic.readinto(buf)
#
# pcm_out() and pcm_in() start the host if it isn't running, wait for a
# device, and take an audiodev.AudioFormat; they need audiodev on the board.
# A rate or channel count the device doesn't take is converted as it passes:
# 22.05 kHz mono on a 48 kHz stereo headset, 16 kHz from a 44.1 kHz mic.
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


def _gcd(a, b):
    while b:
        a, b = b, a % b
    return a


# The converter's state, in an array('i') its viper loop reads: the two
# rates over their common factor, the channels each side, then where it is
# between buffers. The running values are kept plus _BIAS, so a 64-bit
# build, where viper reads 32-bit words unsigned, reads them back right.
_IN, _OUT, _IN_CH, _OUT_CH, _PHASE, _COUNT, _V0, _V1 = range(8)
_BIAS = 1 << 29     # a small int on a 32-bit port, so viper takes it


class _Convert:
    """16-bit PCM from one rate and channel count to another, carried on
    from one buffer to the next. Going down a rate, each frame out is the
    average of the frames in its span, which keeps most of what would fold
    back as noise; going up, it's drawn on a straight line between the
    frames either side. Stereo to mono averages the two; mono to stereo
    copies the one to both. The microphone uses it one way and the speaker
    the other."""

    def __init__(self, in_rate, in_channels, out_rate, out_channels):
        import array

        g = _gcd(in_rate, out_rate)
        self.i = in_rate // g
        self.o = out_rate // g
        self.in_frame = 2 * in_channels
        self.out_frame = 2 * out_channels
        self.state = array.array("i", (self.i, self.o, in_channels, out_channels, 0, 0, _BIAS, _BIAS))
        self._run = _convert
        if self.o > 32767:  # its line, worked in 32 bits, would overflow
            self._run = _convert_py

    def outputs(self, frames):
        """How many frames *frames* coming in make, from where it is now."""
        i, o, ph = self.i, self.o, self.state[_PHASE]
        if i == o:
            return frames
        if i > o:
            return (ph + frames * o) // i
        return max(0, (frames * o - ph + i - 1) // i)

    def inputs(self, outputs):
        """The most frames coming in that make no more than *outputs*."""
        i, o, ph = self.i, self.o, self.state[_PHASE]
        if i == o:
            return outputs
        if i > o:
            return ((outputs + 1) * i - 1 - ph) // o
        return (outputs * i + ph) // o

    def __call__(self, src, dst, frames):
        """Convert *frames* frames of *src* into *dst*, which has room for
        ``outputs(frames)``; returns the frames written."""
        return self._run(src, dst, frames, self.state)


def _convert_py(src, dst, frames, st):
    i, o, in_ch, out_ch = st[_IN], st[_OUT], st[_IN_CH], st[_OUT_CH]
    ph, n, a0, a1 = st[_PHASE], st[_COUNT], st[_V0] - _BIAS, st[_V1] - _BIAS
    stereo = in_ch == 2 and out_ch == 2
    k = 0
    for f in range(frames):
        x0 = _int16(src, 2 * in_ch * f)
        x1 = x0
        if in_ch == 2:
            x1 = _int16(src, 2 * in_ch * f + 2)
            if not stereo:
                x0 = x1 = (x0 + x1) >> 1
        ys = ()
        if i == o:
            ys = ((x0, x1),)
        elif i > o:
            a0 += x0
            a1 += x1
            n += 1
            ph += o
            if ph >= i:
                ph -= i
                ys = ((a0 // n, a1 // n),)
                a0 = a1 = n = 0
        else:
            out = []
            while ph < o:
                out.append(((a0 * (o - ph) + x0 * ph) // o, (a1 * (o - ph) + x1 * ph) // o))
                ph += i
            ph -= o
            a0, a1 = x0, x1
            ys = out
        for y0, y1 in ys:
            at = 2 * out_ch * k
            dst[at] = y0 & 0xFF
            dst[at + 1] = (y0 >> 8) & 0xFF
            if out_ch == 2:
                dst[at + 2] = y1 & 0xFF
                dst[at + 3] = (y1 >> 8) & 0xFF
            k += 1
    st[_PHASE], st[_COUNT], st[_V0], st[_V1] = ph, n, a0 + _BIAS, a1 + _BIAS
    return k


# The same, ten times faster, where the build has viper: about 1.5 ms for 20 ms
# of 48 kHz microphone on an ESP32-S3, which a 48 to 16 kHz microphone spends
# every 20 ms. It is compiled from source on import, as
# displaydev._remotefast is, so this module freezes into any firmware: frozen
# viper compiles for one architecture only, and a port with no native emitter
# can't freeze it at all.
_VIPER_SRC = """
import micropython


@micropython.viper
def _convert_viper(src: ptr16, dst: ptr16, frames: int, st: ptr32) -> int:
    # Floors by hand: native division isn't sure to.
    i = st[0]
    o = st[1]
    in_ch = st[2]
    out_ch = st[3]
    ph = st[4]
    n = st[5]
    a0 = st[6] - 0x20000000
    a1 = st[7] - 0x20000000
    k = 0
    at = 0
    f = 0
    while f < frames:
        x0 = int(src[at])
        if x0 & 0x8000:
            x0 -= 0x10000
        x1 = x0
        if in_ch == 2:
            x1 = int(src[at + 1])
            if x1 & 0x8000:
                x1 -= 0x10000
            if out_ch == 1:
                x0 = (x0 + x1) >> 1
                x1 = x0
        at += in_ch
        f += 1
        if i == o:
            dst[k * out_ch] = x0 & 0xFFFF
            if out_ch == 2:
                dst[k * out_ch + 1] = x1 & 0xFFFF
            k += 1
        elif i > o:
            a0 += x0
            a1 += x1
            n += 1
            ph += o
            if ph >= i:
                ph -= i
                if a0 < 0:
                    y0 = 0 - ((n - 1 - a0) // n)
                else:
                    y0 = a0 // n
                if a1 < 0:
                    y1 = 0 - ((n - 1 - a1) // n)
                else:
                    y1 = a1 // n
                dst[k * out_ch] = y0 & 0xFFFF
                if out_ch == 2:
                    dst[k * out_ch + 1] = y1 & 0xFFFF
                k += 1
                a0 = 0
                a1 = 0
                n = 0
        else:
            while ph < o:
                t0 = a0 * (o - ph) + x0 * ph
                if t0 < 0:
                    y0 = 0 - ((o - 1 - t0) // o)
                else:
                    y0 = t0 // o
                t1 = a1 * (o - ph) + x1 * ph
                if t1 < 0:
                    y1 = 0 - ((o - 1 - t1) // o)
                else:
                    y1 = t1 // o
                dst[k * out_ch] = y0 & 0xFFFF
                if out_ch == 2:
                    dst[k * out_ch + 1] = y1 & 0xFFFF
                k += 1
                ph += i
            ph -= o
            a0 = x0
            a1 = x1
    st[4] = ph
    st[5] = n
    st[6] = a0 + 0x20000000
    st[7] = a1 + 0x20000000
    return k
"""

_convert = _convert_py
try:
    _ns = {}
    exec(_VIPER_SRC, _ns)
    _convert = _ns["_convert_viper"]
    del _ns
except (ImportError, AttributeError, NameError, SyntaxError, ValueError):
    pass  # no viper: CircuitPython, CPython, or a build without the native emitter
except MemoryError:
    # Native code needs executable internal RAM, which Bluetooth Classic can
    # use up on an ESP32: the Python converter plays the same samples.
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


def _nearest(found, direction, rate, channels):
    """The 16-bit stream, and its rate, nearest *rate* and *channels*: the
    rate itself, else its smallest whole multiple (an even average down),
    else the next rate up, else the highest below; the channels asked for
    before the other count."""
    best = None
    for s in found:
        if s.direction != direction or s.bits != 16 or s.channels not in (1, 2):
            continue
        for r in s.rates:      # none known: a clock that wouldn't say
            if not rate or r == rate:
                fit = (0, 0)
            elif r > rate and r % rate == 0:
                fit = (1, r)
            elif r > rate:
                fit = (2, r)
            else:
                fit = (3, -r)
            key = fit + (s.channels != (channels or s.channels),)
            if best is None or key < best[0]:
                best = (key, s, r)
    return (best[1], best[2]) if best else (None, None)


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
        self.stream_rate = rate
        ring_channels = channels
        if s is None and channels == 1 and self._direction == _uac.IN and bits in (None, 16):
            # A stereo-only microphone (a webcam's, often) for a mono
            # consumer: take its 16-bit stereo, and C averages each frame to
            # one sample as the packets land.
            s = _uac.choose(found, self._direction, rate, 2, 16)
            self.downmix = s is not None
        if s is None and bits in (None, 16) and (rate or channels):
            # Nothing at that rate and channel count: the nearest 16-bit
            # stream, and _Convert between the two as the PCM passes.
            s, self.stream_rate = _nearest(found, self._direction, rate, channels)
            if s is not None:
                self.downmix = self._direction == _uac.IN and channels == 1 and s.channels == 2
        if s is None:
            raise ValueError("no %s stream matching rate=%s channels=%s bits=%s; it offers: %s" % (
                self._direction, rate, channels, bits, ", ".join(_uac.describe(x) for x in found)))
        self.stream = s
        if not self.stream_rate:
            self.stream_rate = max(s.rates) if s.rates else 48000
        ring_channels = 1 if self.downmix else s.channels
        self.rate = rate or self.stream_rate
        self.channels = channels or ring_channels
        self.bits = s.bits
        self.frame_bytes = self.channels * s.frame_bytes
        self._ring_frame = ring_channels * s.frame_bytes
        #: None, or the `_Convert` between what's read or written here and
        #: the device's own rate and channels.
        self._convert = None
        if self.rate != self.stream_rate or self.channels != ring_channels:
            if self._direction == _uac.IN:
                self._convert = _Convert(self.stream_rate, ring_channels, self.rate, self.channels)
            else:
                self._convert = _Convert(self.rate, self.channels, self.stream_rate, ring_channels)
        self._scratch = None
        self._ring_bytes = _DEFAULT_RING
        if ring_ms:
            self._ring_bytes = max(1, (self.stream_rate * ring_ms + 999) // 1000) * self._ring_frame
        self._ring = None
        self._open = False
        self._last = (0, 0, 0, 0, 0, 0)
        self._unit = None

    @property
    def converts(self):
        """True when the device runs at another rate or channel count than
        the PCM read or written here, which is converted as it passes."""
        return self._convert is not None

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

    def _needs_mic_settle(self):
        return (self._direction == _uac.IN and self.stream.endpoint == 0x83
                and getattr(self.dev, "idVendor", None) == 0x1620
                and getattr(self.dev, "idProduct", None) == 0x0B21)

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
            if self._needs_mic_settle():
                # On the first open after enumeration the 1620 can take
                # eight USB frames after SET_INTERFACE to supply audio,
                # even with the sample rate already selected.
                time.sleep_ms(15)
            if self.downmix:
                _usbhost.host_stream(self._id, s.endpoint, ring, s.max_packet & 0x7FF, rate=rate,
                                   frame=self._ring_frame, downmix=True)
            else:
                _usbhost.host_stream(self._id, s.endpoint, ring, s.max_packet & 0x7FF, rate=rate,
                                   frame=self._ring_frame)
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
    """A USB speaker, headset or DAC: PCM written here plays.

    A rate or channel count the speaker doesn't take is played anyway: mono
    or 22.05 kHz on a 44.1 or 48 kHz stereo speaker. It opens at the nearest
    16-bit stream it offers, ``stream_rate``, and what's written is
    converted as it goes (``converts`` is True). An audio pump can't write
    to a converted stream, so ``c_sink()`` then raises."""

    _direction = _uac.OUT

    def start(self):
        if not self._open:
            self._start(Ring(max(self._ring_bytes, 2 * (self.stream.max_packet & 0x7FF))), self.stream_rate)

    def write(self, buf):
        """Queue PCM; returns the bytes taken, whole frames, maybe fewer
        than given when the ring is full."""
        try:
            c = self._convert
            if c is None:
                return _usbhost.host_stream_write(self._id, self.stream.endpoint, buf)
            room = _usbhost.host_stream_space(self._id, self.stream.endpoint) // self._ring_frame
            frames = min(len(buf) // self.frame_bytes, c.inputs(room))
            if frames <= 0:
                return 0
            need = c.outputs(frames) * self._ring_frame
            if self._scratch is None or len(self._scratch) < need:
                self._scratch = bytearray(need)
            made = c(buf, self._scratch, frames) * self._ring_frame
            _usbhost.host_stream_write(self._id, self.stream.endpoint, memoryview(self._scratch)[:made])
            return frames * self.frame_bytes
        except OSError as e:
            _gone(e, "speaker")

    def space(self):
        """Bytes a write can take right now. Both raise ``OSError``, with
        the host's errno, once the speaker is unplugged."""
        try:
            room = _usbhost.host_stream_space(self._id, self.stream.endpoint)
        except OSError as e:
            _gone(e, "speaker")
        c = self._convert
        return room if c is None else c.inputs(room // self._ring_frame) * self.frame_bytes

    def queued(self):
        """Bytes written and not yet sent."""
        if not self._open:
            return 0
        return self._ring.any() // self._ring_frame * self.rate // self.stream_rate * self.frame_bytes

    def c_sink(self):
        """The playing stream as a C sink (pcm_c_sink.h), by value: for
        another native module to write PCM from its own task, the
        interpreter out of the path. Starts the stream if it isn't running.
        The sink dies when the stream stops; ask again after a restart."""
        if self._convert is not None:
            raise ValueError("the speaker plays %d Hz, %d channels, and a C sink would skip the conversion "
                             "from %d Hz, %d channels" % (self.stream_rate, self._ring_frame // 2,
                                                          self.rate, self.channels))
        self.start()
        return _usbhost.host_stream_c_sink(self._id, self.stream.endpoint, self.channels, self.bits)


class Microphone(_Stream):
    """A USB microphone or audio interface input: PCM read here.

    ``channels=1`` on a microphone that only offers two (16-bit) gives one
    anyway: each frame arrives as the mean of its two samples, and
    ``downmix`` is True.

    A microphone that arrives muted is unmuted as it starts. Its gain stays
    where the device keeps it: ``volume()`` sets it.

    A rate the microphone doesn't offer is recorded anyway: 16 kHz from a
    44.1 or 48 kHz microphone. It records at the nearest rate it offers,
    ``stream_rate``, a whole multiple first, and what's read is converted
    (``converts`` is True). Going down, each frame read is the plain
    average of the microphone's frames in its span, which suits voice."""

    _direction = _uac.IN

    def start(self, ring=None):
        """Start recording. Pass an `audiodev.pump.Ring` for the bus to feed
        directly. It takes 16-bit samples at this stream's rate and channel
        count. In that mode ``read()`` returns zero.

        On the 1620:0B21 adapter this waits for the first packet of audio.
        If the microphone keeps returning empty packets, it closes the
        stream and raises OSError."""
        if not self._open:
            if ring is None:
                ring = Ring(max(self._ring_bytes, 2 * (self.stream.max_packet & 0x7FF)))
            elif self.bits != 16:
                raise ValueError("an audiodev.pump.Ring needs 16-bit audio (stream is %d-bit)" % self.bits)
            elif self._convert is not None:
                raise ValueError("an audiodev.pump.Ring takes the microphone's own rate and channels, "
                                 "%d Hz" % self.stream_rate)
            self._unmute()
            self._start(ring, 0)
            if self._needs_mic_settle():
                try:
                    # A successful USB completion can still be empty.
                    # Wait for audio bytes, including digital silence.
                    for _ in range(32):
                        time.sleep_ms(2)
                        if self.stats()[1]:
                            return
                    raise OSError("USB microphone 1620:0B21 returned no audio data")
                except BaseException:
                    self.stop()
                    raise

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
        c = self._convert
        if c is None:
            n = min(len(buf), r.any())
            n -= n % self.frame_bytes
            return r.readinto(buf, n) if n else 0
        frames = min(c.inputs(len(buf) // self.frame_bytes), r.any() // self._ring_frame)
        if frames <= 0:
            return 0
        need = frames * self._ring_frame
        if self._scratch is None or len(self._scratch) < need:
            self._scratch = bytearray(need)
        r.readinto(self._scratch, need)
        return c(self._scratch, buf, frames) * self.frame_bytes

    def queued(self):
        """Bytes recorded and not yet read, at the rate read."""
        r = self._ring
        if not self._open or not isinstance(r, Ring):
            return 0
        c = self._convert
        if c is None:
            return r.any()
        return c.outputs(r.any() // self._ring_frame) * self.frame_bytes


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
    graph must be 16-bit at the speaker's rate and channel count: given
    another format, ``play()`` raises ``audiodev.AudioPumpError``. Only with
    ``pump=False``, a speaker that converts the format itself, or a firmware
    without that pump is the graph pulled on the interpreter thread, as
    follows.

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
    out = pcm_out(format, **kwargs)
    if out.speaker.converts:
        pump = False    # the pump writes the graph as it is, unconverted
    return AudioOut(out, pump=pump, chunk_ms=chunk_ms,
                    lookahead_chunks=lookahead_chunks, max_catchup_chunks=max_catchup_chunks)
