# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# Board code formats with %, as the other board libraries do.
# ruff: noqa: UP031

"""`sounds`, `music` and `tone`: sound effects, a music track and generated notes."""

import array
import math
import struct
import sys
import time

try:
    from time import sleep_ms as _sleep_ms, ticks_diff as _ticks_diff, ticks_us as _ticks_us
except ImportError:
    def _sleep_ms(ms):
        time.sleep(ms / 1000)

    def _ticks_diff(now, start):
        return now - start

    def _ticks_us():
        return int(time.monotonic() * 1000000)

from .resources import Folder, read_bytes

# The rate gamekit mixes at when the speaker offers it, and the rate Ogg and MP3 files must have.
RATE = 44100
CHANNELS = 2
VOICES = 8
MUSIC_VOICE = 0

# How much of a compressed file is decoded ahead: 100 ms of 44.1 kHz stereo, 17,640 bytes.
# The interpreter-fed ring holds twice that, about 200 ms. Nothing fills it while a game frame runs,
# so it has to outlast a slow frame or a garbage collection, on top of the 90 ms the pump can
# run ahead into the desktop's output ring.
_FILE_AHEAD = RATE * CHANNELS * 2 // 10


class _VorbisFeed:
    """Keep the mixer's native worker supplied while it borrows the decoder's file."""

    def __init__(self, sample, loop, ring, file, offset):
        self.sample = sample
        self.loop = loop
        self.ring = ring
        self._file = file
        self._offset = offset
        self._feeding = False

    @classmethod
    def open(cls, pump, sample, loop):
        if type(sample).__name__ != "VorbisDecoder" or not pump.available("Decode"):
            return None
        file = getattr(sample, "file", None)
        if not all(hasattr(file, name) for name in ("readinto", "seek", "tell")):
            return None
        if hasattr(file, "seekable") and not file.seekable():
            return None

        offset = file.tell()
        worker = None
        ready = False
        try:
            file.seek(0)
            try:
                worker = pump.module().Decode(file, codec="vorbis", loop=loop, ahead=64 * 1024)
            except ValueError:
                # Valid headers can exceed the worker's compressed input buffer.
                return None
            if worker.sample_rate != sample.sample_rate:
                return None
            feed = cls(sample, loop, worker, file, offset)
            ready = feed._prime()
            return feed if ready else None
        finally:
            if not ready:
                if worker is not None:
                    worker.deinit()
                file.seek(offset)

    def _stats(self):
        _, _, _, _, state, queued, _, error = self.ring.stats()
        if error:
            raise OSError("Vorbis decode failed (%d)" % error)
        return state, queued

    def _prime(self):
        # The mixer pulls immediately, so a one-shot needs a full block or a
        # completed tail. For loops, require 50 ms before the first rewind:
        # the worker parks at EOF until the next game frame services it.
        minimum = 1024
        if self.loop:
            minimum = max(minimum, self.ring.sample_rate * self.ring.channel_count * 2 // 20)
        start = _ticks_us()
        while True:
            state, queued = self._stats()
            if queued >= minimum or state == 3:
                return True
            if _ticks_diff(_ticks_us(), start) >= 20000:
                return False
            # Decode primes its compressed input at construction. Feeding a
            # loop now could reopen a short clip and count multiple laps.
            if not self.loop:
                self.service()
            _sleep_ms(1)

    def service(self):
        if self._feeding:
            return 0
        self._feeding = True
        try:
            return self.ring.feed()
        finally:
            self._feeding = False

    def finished(self):
        state, queued = self._stats()
        return state == 3 and queued == 0

    def deinit(self):
        if self.ring is not None:
            self.ring.deinit()
            self.ring = None
            self._file.seek(self._offset)


class _Engine:
    """Owns the speaker and the mixer, and makes them on first use.

    Without a speaker, or with ``enabled`` set False, everything still keeps its state (what is
    playing, the volume) and makes no sound. ``error`` says why a speaker wasn't opened.
    """

    _output_hold = None

    def __init__(self):
        self.enabled = True
        self.rate = RATE  # what the mixer runs at: RATE, or the nearest rate the speaker offers
        self.error = None
        self._factory = None
        self._tried = False
        self.out = None
        self.mixer = None
        self._next = 1
        self._serial = 0
        self._owner = [0] * VOICES
        self._again = {}
        self._pump = None  # audiodev.pump, when the mixer is pulled on a thread of its own
        self.loop_buffer_ms = 0  # Size the interpreter-fed ring for loops.
        self._feeds = {}  # voice -> [file feed, underruns once empty, resampler]
        self._converters = {}  # voice -> the converter around a sample the pump didn't feed

    def ensure(self):
        """Open the speaker the first time a sound is played; return True if there is one."""
        if self.mixer is not None:
            return True
        if not self.enabled or self._tried:
            return False
        self._tried = True
        try:
            import audiodev
            import audiomixer

            open_out = _default_output() if self._factory is None else self._factory
            self.rate = _rate_offered(open_out)
            fmt = audiodev.AudioFormat(self.rate, CHANNELS, 16)
            if self._factory is None:
                self.out = open_out(fmt)
            else:
                try:
                    self.out = open_out(fmt)
                except Exception as exc:
                    self.error = exc
                    return False
            self.mixer = audiomixer.Mixer(
                voice_count=VOICES, sample_rate=self.rate, channel_count=CHANNELS,
                bits_per_sample=16, samples_signed=True,
            )
            # Register the empty mixer before a file-backed voice joins the graph.
            self.out.play(self.mixer)
            # Compressed files need feeding from here only if the output handed the mixer to the pump.
            self._pump = _threaded_pump() if self.out.pumped is True else None
            if self._output_hold is not None:
                self.out.pause()
        except (ImportError, OSError, ValueError) as exc:
            # No audio library or backend, no device to open, or a speaker that won't open: play
            # silently.
            self.error = exc
            self._close_output()
            self.mixer = None
            return False
        return True

    def _hold_output(self, game):
        # A script can queue voices before the window opens. Hold the output clock through setup.
        if self._output_hold is None and self.out is not None:
            self.out.pause()
        self._output_hold = game

    def _release_output(self, game):
        if self._output_hold is not game:
            return
        self._output_hold = None
        if self.out is not None:
            self.out.resume()

    def _close_output(self):
        if self.out is not None:
            for release in (self.out.stop, self.out.close):
                try:
                    release()
                except OSError:
                    pass  # The speaker is dropped even if it fails to stop or close.
        self.out = None

    def reset(self):
        """Close the speaker and forget it, so the next sound opens it again."""
        self._output_hold = None
        self._close_output()
        self.mixer = None
        for index in set(self._feeds) | set(self._converters):
            self._release(index)
        self._pump = None
        self._tried = False
        self.error = None
        self._factory = None
        self._next = 1
        self._owner = [0] * VOICES
        self._again = {}

    def service(self):
        """Keep the speaker fed, and start the next round of a compressed sound with loops left."""
        self._feed()  # before the output: on a desktop, servicing it is what pulls the rings
        if self.out is not None and self._output_hold is None:
            self.out.service()
        if self._again and self.mixer is not None:
            voices = self.mixer.voice
            for index in list(self._again):
                serial, make, left, level = self._again[index]
                if self._owner[index] != serial:
                    del self._again[index]
                elif not voices[index].playing:
                    if left <= 0:
                        del self._again[index]
                    else:
                        self._again[index] = (serial, make, left - 1, level)
                        voices[index].level = level
                        self.start(index, make())

    def start(self, index, sample, loop=False):
        """Play ``sample`` on voice ``index``.

        `Prefetch` feeds compressed files for the mixer. `service` keeps each voice supplied.
        """
        self.halt(index)
        voice = self.mixer.voice[index]
        if self._pump is None or self._pump.pumpable(sample):
            playing = self._at_mixer_rate(sample)
            voice.play(playing, loop=loop)
            if playing is not sample:
                self._converters[index] = playing
            return
        feed = converter = None
        try:
            feed = _VorbisFeed.open(self._pump, sample, bool(loop))
            if feed is None:
                frames, ahead = 256, _FILE_AHEAD
                if loop and self.loop_buffer_ms > 200:
                    frames = 1024
                    ahead = sample.sample_rate * sample.channel_count * self.loop_buffer_ms // 1000
                feed = self._pump.Prefetch(sample, loop=loop, frames=frames, min_bytes=ahead)
                self._refill(feed)
            playing = self._at_mixer_rate(feed.ring)
            if playing is not feed.ring:
                converter = playing
            voice.play(playing)
            self._feeds[index] = [feed, None, converter]
        except BaseException:
            try:
                voice.stop()
                if converter is not None:
                    converter.deinit()
            finally:
                try:
                    if feed is not None:
                        feed.deinit()
                finally:
                    sample.deinit()
            raise

    def _at_mixer_rate(self, sample):
        """Return ``sample``, or a converter around it when its rate isn't the mixer's."""
        if getattr(sample, "sample_rate", self.rate) == self.rate:
            return sample
        import audiospeed

        return audiospeed.Resampler(sample)

    def halt(self, index):
        """Stop voice ``index`` and let go of what was feeding it."""
        self.mixer.voice[index].stop()
        self._release(index)

    def _release(self, index):
        converter = self._converters.pop(index, None)
        if converter is not None:
            converter.deinit()
        fed = self._feeds.pop(index, None)
        if fed is not None:
            if fed[2] is not None:
                fed[2].deinit()
            fed[0].deinit()
            fed[0].sample.deinit()

    def _refill(self, feed):
        if feed.loop and self.loop_buffer_ms > 200 and not isinstance(feed, _VorbisFeed):
            # Leave room for a decoder block. Bound the work by the space
            # available on entry, even while the mixer drains the ring.
            room = feed.ring.space() - 8192
            if room > 0:
                feed.service(limit=room)
        else:
            feed.service()

    def _feed(self):
        """Top up each file's ring, and stop a voice once its file has played out.

        A Decode sample tells the mixer when it ends. An ordinary ring gives
        silence, so wait for an underrun after the file is read and the ring is
        empty. In either case the mixer has used the last block before release.
        """
        for index in list(self._feeds):
            fed = self._feeds[index]
            feed = fed[0]
            self._refill(feed)
            if feed.finished():
                if isinstance(feed, _VorbisFeed):
                    if not self.mixer.voice[index].playing:
                        self._release(index)
                    continue
                underruns = feed.ring.stats()[3]
                if fed[1] is None:
                    fed[1] = underruns
                elif underruns > fed[1]:
                    self.halt(index)

    def play(self, sample, loop=False, level=1.0, again=None):
        """Play a sample on the next sound voice; return a token for `stop`, or None with no speaker.

        ``again`` is ``(make, times)``: after the sample ends, play ``make()`` that many more times.
        """
        if not self.ensure():
            return None
        voices = self.mixer.voice
        index = None
        for i in range(1, VOICES):
            if not voices[i].playing:
                index = i
                break
        if index is None:
            index = self._next
            self._next = self._next % (VOICES - 1) + 1
        voices[index].level = level
        self.start(index, sample, loop)
        self._serial += 1
        self._owner[index] = self._serial
        self._again.pop(index, None)
        if again is not None and again[1] > 0:
            self._again[index] = (self._serial, again[0], again[1], level)
        return (index, self._serial)

    def stop(self, token):
        """Stop the sound a `play` token names, unless its voice has since been given to another sound."""
        if token is None or self.mixer is None:
            return
        index, serial = token
        if self._owner[index] == serial:
            self._owner[index] = 0
            self._again.pop(index, None)
            self.halt(index)


def _default_output():
    import audiodev.auto
    import boarddev

    # A tone-only speaker can't play a mixer, nor can CircuitPython's bare I2SOut.
    board = boarddev.audio_provider()
    plays_mixer = (
        "audio_out" in getattr(board, "PERIPHERALS", ())
        and getattr(getattr(board, "AUDIO_OUT", None), "kind", "pcm") == "pcm"
        and sys.implementation.name != "circuitpython"
    )
    return board.audio_out if plays_mixer else audiodev.auto.audio_out


def _rate_offered(open_out):
    """Return the rate to mix at: ``RATE`` if the speaker takes it, else the nearest it offers.

    A speaker whose capability lists no rates (``None``) takes any.
    """
    rates = getattr(getattr(open_out, "capability", None), "rates", None)
    if not rates or RATE in rates:
        return RATE
    return min(rates, key=lambda rate: abs(rate - RATE))


def _threaded_pump():
    """Return ``audiodev.pump`` if it pulls samples on a thread of its own, or None."""
    try:
        from audiodev import pump
    except ImportError:
        return None
    return pump if pump.available() and pump.threaded() else None


engine = _Engine()


def _parse_wav(data):
    """Return ``(rate, channels, bits, frames_bytes)`` from a PCM WAV file's bytes."""
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise ValueError("not a WAV file")
    pos = 12
    fmt = None
    body = None
    while pos + 8 <= len(data):
        kind = data[pos:pos + 4]
        size = struct.unpack_from("<I", data, pos + 4)[0]
        if kind == b"fmt ":
            tag, channels, rate, _, _, bits = struct.unpack_from("<HHIIHH", data, pos + 8)
            if tag not in (1, 0xFFFE):
                raise ValueError("only PCM WAV files are supported")
            fmt = (rate, channels, bits)
        elif kind == b"data":
            body = data[pos + 8:pos + 8 + size]
        pos += 8 + size + (size & 1)
    if fmt is None or body is None:
        raise ValueError("WAV file has no fmt or data chunk")
    return fmt[0], fmt[1], fmt[2], body


def _zeros(count):
    """Return an ``array('h')`` of ``count`` zeros."""
    return array.array("h", bytes(count * 2))


def pcm_for_mixer(rate, channels, bits, body, target=None):
    """Convert PCM bytes to 16-bit stereo at ``target`` Hz, default the mixer's; returns an ``array('h')``."""
    target = engine.rate if target is None else target
    if channels not in (1, 2):
        raise ValueError("only mono and stereo WAV files are supported")
    if bits == 8:
        samples = array.array("h", [(b - 128) << 8 for b in body])
    elif bits == 16:
        # Raw bytes in, native 16-bit samples out: the WAV format is little-endian.
        usable = len(body) - len(body) % 2
        samples = array.array("h", bytes(body[:usable]))
    else:
        raise ValueError("only 8 and 16 bit WAV files are supported")
    frames = len(samples) // channels
    if rate == target and channels == 2:
        return samples[:frames * 2]
    count = frames if rate == target else frames * target // rate
    out = _zeros(count * 2)
    for i in range(count):
        at = i if rate == target else min(frames - 1, i * rate // target)
        if channels == 1:
            out[2 * i] = out[2 * i + 1] = samples[at]
        else:
            out[2 * i] = samples[2 * at]
            out[2 * i + 1] = samples[2 * at + 1]
    return out


def _repeat(pcm, times):
    """Return ``pcm`` end to end ``times`` times."""
    size = len(pcm)
    out = _zeros(size * times)
    for i in range(times):
        out[i * size:(i + 1) * size] = pcm
    return out


def _sample_from_pcm(pcm):
    import audiocore

    return audiocore.RawSample(pcm, sample_rate=engine.rate, channel_count=CHANNELS)


class Sound:
    """One sound. Get it from ``sounds.<name>`` and call `play`.

    Attributes:
        name (str): Its file name without the extension.
    """

    def __init__(self, name, path=None, pcm=None):
        self.name = name
        self.path = path
        self._pcm = pcm
        self._stream = path is not None and not path.lower().endswith(".wav")
        self._volume = 1.0
        self._voice = None
        self._length = None

    def _wav(self):
        engine.ensure()  # the speaker decides the rate the sound is made at
        if self._pcm is None:
            rate, channels, bits, body = _parse_wav(read_bytes(self.path))
            self._pcm = pcm_for_mixer(rate, channels, bits, body)
        return self._pcm

    def get_length(self):
        """Return the sound's length in seconds, or None for a compressed file."""
        if self._stream:
            return None
        return len(self._wav()) / (engine.rate * CHANNELS)

    def get_volume(self):
        return self._volume

    def set_volume(self, volume):
        """Set the volume from 0.0 to 1.0, for the next `play`."""
        self._volume = max(0.0, min(1.0, float(volume)))

    def _sample(self):
        if self._stream:
            return open_stream(self.path)
        return _sample_from_pcm(self._wav())

    def play(self, loops=0):
        """Play the sound ``loops`` more times after the first: ``0`` once, ``2`` three times.

        ``loops=-1`` repeats it until `stop`. A WAV with ``loops`` above 0 is made longer in memory
        so the repeats join without a gap; an Ogg or MP3 starts its next round on the frame after
        it ends.
        """
        if not engine.ensure():
            return
        if loops < 0:
            self._voice = engine.play(self._sample(), loop=True, level=self._volume)
        elif self._stream:
            again = (self._sample, loops) if loops else None
            self._voice = engine.play(self._sample(), level=self._volume, again=again)
        else:
            pcm = self._wav()
            if loops:
                pcm = _repeat(pcm, loops + 1)
            self._voice = engine.play(_sample_from_pcm(pcm), level=self._volume)

    def stop(self):
        """Stop it if it is playing. Another sound that took its voice is left alone."""
        engine.stop(self._voice)
        self._voice = None


class _StereoStream:
    """Give the CPython mixer interleaved stereo from a mono decoder."""

    channel_count = CHANNELS
    bits_per_sample = 16
    samples_signed = True

    def __init__(self, source):
        import audiocore

        self._core = audiocore
        self._source = source
        self.sample_rate = source.sample_rate
        self.max_buffer_length = audiocore.get_structure(source)[2] * CHANNELS

    def _reset_buffer(self, single_channel_output=False, audio_channel=0):
        self._core.reset_buffer(self._source)

    def _get_buffer(self, single_channel_output=False, audio_channel=0):
        status, block = self._core.get_buffer(self._source)
        if not block:
            return status, b""
        mono = memoryview(block).cast("B").cast("h")
        stereo = memoryview(bytearray(mono.nbytes * CHANNELS)).cast("h")
        for i, value in enumerate(mono):
            stereo[2 * i] = stereo[2 * i + 1] = value
        return status, stereo

    def deinit(self):
        self._source.deinit()

    __del__ = deinit


def open_stream(path):
    """Open a 44100 Hz mono or stereo Ogg Vorbis or MP3 file as a mixer sample."""
    lower = path.lower()
    if lower.endswith(".ogg"):
        import audiovorbis

        sample = audiovorbis.VorbisDecoder(path)
    elif lower.endswith(".mp3"):
        import audiomp3

        sample = audiomp3.MP3Decoder(path)
    else:
        raise ValueError("can't play %s" % path)
    rate, channels = sample.sample_rate, sample.channel_count
    if rate != RATE or channels not in (1, CHANNELS):
        sample.deinit()
        raise ValueError(
            "%s is %d Hz with %d channels; gamekit plays %d Hz mono or stereo"
            % (path, rate, channels, RATE)
        )
    # Native mixers already duplicate mono samples into both channels.
    if channels == 1 and sys.implementation.name == "cpython":
        return _StereoStream(sample)
    return sample


class Sounds(Folder):
    """``sounds.<name>``: look a sound up in the ``sounds`` folder the first time it is used."""

    kind = "sound"
    folder = "sounds"
    extensions = (".wav", ".ogg", ".mp3")

    def _load(self, name, path):
        return Sound(name, path)


_NOTES = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def note_hz(pitch):
    """Return the frequency of a note name such as ``"A4"``, ``"C#5"`` or ``"Bb3"``, or of a number of Hz."""
    if isinstance(pitch, (int, float)):
        return float(pitch)
    name = pitch.strip()
    semitone = _NOTES[name[0].upper()]
    rest = name[1:]
    if rest[:1] == "#":
        semitone += 1
        rest = rest[1:]
    elif rest[:1] in ("b", "B") and len(rest) > 1:
        semitone -= 1
        rest = rest[1:]
    octave = int(rest)
    midi = 12 * (octave + 1) + semitone
    return 440.0 * 2 ** ((midi - 69) / 12.0)


class Tone:
    """``tone.play("A4", 0.5)``: a sine note, made when asked for and kept for next time."""

    def __init__(self):
        self._cache = {}

    def create(self, pitch, duration):
        """Return a `Sound` of a sine wave at ``pitch`` (a note name or Hz) lasting ``duration`` seconds."""
        key = (pitch, duration)
        sound = self._cache.get(key)
        if sound is None:
            engine.ensure()  # the speaker decides the rate the note is made at
            rate = engine.rate
            hz = note_hz(pitch)
            frames = max(1, int(rate * duration))
            fade = min(frames // 2, rate // 200)
            pcm = _zeros(frames * 2)
            two_pi_over = 2 * math.pi * hz / rate
            for i in range(frames):
                level = 12000
                if i < fade:
                    level = level * i // fade
                elif frames - i < fade:
                    level = level * (frames - i) // fade
                v = int(math.sin(two_pi_over * i) * level)
                pcm[2 * i] = v
                pcm[2 * i + 1] = v
            sound = Sound("tone:%s" % (pitch,), pcm=pcm)
            self._cache[key] = sound
        return sound

    def play(self, pitch, duration):
        """Play a note now."""
        self.create(pitch, duration).play()


class Music:
    """``music.play("theme")``: one track at a time, from the ``music`` folder.

    Without a speaker the state still tracks (`is_playing`, `get_volume`), so a game behaves
    the same on a machine with no audio.
    """

    def __init__(self):
        self._base = "."
        self._volume = 1.0
        self._name = None
        self._loop = False
        self._paused = False
        self._fade = None
        self._started = False
        self._length = None
        self._elapsed = 0.0
        self._path = None
        self._pcm = None
        self._tail = False

    def set_base(self, base):
        """Look for tracks in ``base/music``."""
        self._base = base

    def forget(self):
        """Clear the last track's path and timing after it has stopped."""
        self._path = None
        self._length = None
        self._elapsed = 0.0

    def _find(self, name):
        from .resources import exists

        for ext in (".ogg", ".mp3", ".wav"):
            path = self._base + "/music/" + name + ext
            if exists(path):
                return path
        raise KeyError("No music found named %r in %s/music" % (name, self._base))

    def _launch(self, offset=0.0):
        """Start the voice from ``offset`` seconds in. A compressed track can't seek, so it starts over."""
        if not engine.ensure():
            return
        engine.mixer.voice[MUSIC_VOICE].level = self._volume
        self._tail = False
        if self._pcm is None:
            engine.start(MUSIC_VOICE, open_stream(self._path), self._loop)
            return
        pcm = self._pcm
        loop = self._loop
        if offset > 0:
            frame = int(offset * engine.rate) % (len(pcm) // 2)
            pcm = pcm[frame * 2:]
            if loop:
                # The rest of this round plays once, then `tick` starts the whole track looping.
                loop = False
                self._tail = True
        engine.start(MUSIC_VOICE, _sample_from_pcm(pcm), loop)

    def _start(self, name, loop):
        path = self._find(name)
        self.stop()
        self._name = name
        self._loop = loop
        self._path = path
        self._paused = False
        self._fade = None
        self._elapsed = 0.0
        self._length = None
        self._pcm = None
        if path.lower().endswith(".wav"):
            engine.ensure()  # the speaker decides the rate the track is made at
            rate, channels, bits, body = _parse_wav(read_bytes(path))
            self._pcm = pcm_for_mixer(rate, channels, bits, body)
            self._length = len(self._pcm) / (engine.rate * CHANNELS)
        self._launch()
        self._started = True

    def play(self, name):
        """Play a track from the start and repeat it."""
        self._start(name, True)

    def play_once(self, name):
        """Play a track once; the game's ``on_music_end`` is called when it finishes."""
        self._start(name, False)

    def stop(self):
        """Stop the track."""
        if engine.mixer is not None:
            engine.halt(MUSIC_VOICE)
        self._name = None
        self._started = False
        self._paused = False
        self._fade = None
        self._pcm = None
        self._tail = False

    def pause(self):
        """Hold the track where it is: it stops sounding and its position stops moving."""
        if self._name is not None and not self._paused:
            self._paused = True
            if engine.mixer is not None:
                engine.halt(MUSIC_VOICE)

    def unpause(self):
        """Carry on after `pause`. A WAV carries on from where it was; an Ogg or MP3 starts over."""
        if self._paused:
            self._paused = False
            if self._pcm is None:
                self._elapsed = 0.0
            self._launch(self._elapsed)

    def fadeout(self, seconds):
        """Fade the track to nothing over ``seconds``, then stop it. A paused track just stops."""
        if self._name is None:
            return
        if self._paused:
            self.stop()
        else:
            self._fade = [float(seconds), float(seconds)]

    def set_volume(self, volume):
        """Set the volume from 0.0 to 1.0."""
        self._volume = max(0.0, min(1.0, float(volume)))
        if engine.mixer is not None and not self._paused:
            engine.mixer.voice[MUSIC_VOICE].level = self._volume

    def get_volume(self):
        return self._volume

    def is_playing(self, name=None):
        """Say whether a track is playing, or whether this one is."""
        if self._name is None or self._paused:
            return False
        return name is None or name == self._name

    def tick(self, dt):
        """Step fades and notice a track ending. Returns True once when a track has just finished."""
        if self._name is None or self._paused:
            return False
        if self._fade is not None:
            self._fade[0] -= dt
            if self._fade[0] <= 0:
                self.stop()
                return False
            level = self._volume * self._fade[0] / self._fade[1]
            if engine.mixer is not None:
                engine.mixer.voice[MUSIC_VOICE].level = level
        self._elapsed += dt
        if self._tail and engine.mixer is not None and not engine.mixer.voice[MUSIC_VOICE].playing:
            self._elapsed %= self._length
            self._launch()
        if self._loop:
            return False
        if engine.mixer is not None:
            finished = not engine.mixer.voice[MUSIC_VOICE].playing
        else:
            finished = self._length is not None and self._elapsed >= self._length
        if finished:
            self._name = None
            self._started = False
            self._pcm = None
            return True
        return False


sounds = Sounds()
music = Music()
tone = Tone()
