# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# Board code formats with %, as the other board libraries do.
# ruff: noqa: UP031

"""`sounds`, `music` and `tone`: sound effects, a music track and generated notes."""

import array
import math
import struct

from .resources import Folder, read_bytes

RATE = 44100
CHANNELS = 2
VOICES = 8
MUSIC_VOICE = 0


class _Engine:
    """Owns the speaker and the mixer, and makes them on first use.

    Without a speaker, or with ``enabled`` set False, everything still keeps its state (what is
    playing, the volume) and makes no sound. ``error`` says why a speaker wasn't opened.
    """

    def __init__(self):
        self.enabled = True
        self.error = None
        self._tried = False
        self.out = None
        self.mixer = None
        self._next = 1

    def ensure(self):
        """Open the speaker the first time a sound is played; return True if there is one."""
        if self.mixer is not None:
            return True
        if not self.enabled or self._tried:
            return False
        self._tried = True
        try:
            import audiodev
            import audiodev.auto
            import audiomixer

            self.out = audiodev.auto.audio_out(audiodev.AudioFormat(RATE, CHANNELS, 16))
            self.mixer = audiomixer.Mixer(
                voice_count=VOICES, sample_rate=RATE, channel_count=CHANNELS,
                bits_per_sample=16, samples_signed=True,
            )
            self.out.play(self.mixer)
        except Exception as exc:  # noqa: BLE001 - any failure to open the speaker means no sound
            self.error = exc
            self.out = None
            self.mixer = None
            return False
        return True

    def reset(self):
        """Close the speaker and forget it, so the next sound opens it again."""
        if self.out is not None:
            try:
                self.out.stop()
                self.out.close()
            except Exception:  # noqa: BLE001, S110 - a speaker that won't close is dropped anyway
                pass
        self.out = None
        self.mixer = None
        self._tried = False
        self.error = None
        self._next = 1

    def service(self):
        """Keep the speaker fed. The game loop calls this once a frame."""
        if self.out is not None:
            self.out.service()

    def play(self, sample, loop=False, level=1.0):
        """Play a sample on the next sound voice and return its index, or None with no speaker."""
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
        voice = voices[index]
        voice.level = level
        voice.play(sample, loop=loop)
        return index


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


def pcm_for_mixer(rate, channels, bits, body):
    """Convert PCM bytes to 16-bit stereo at the mixer's rate; returns an ``array('h')``."""
    if bits == 8:
        samples = array.array("h", [(b - 128) << 8 for b in body])
    elif bits == 16:
        usable = len(body) - len(body) % 2
        samples = array.array("h")
        samples.frombytes(bytes(body[:usable]))
    else:
        raise ValueError("only 8 and 16 bit WAV files are supported")
    frames = len(samples) // channels
    if channels == 1:
        left = samples
        right = samples
    elif channels == 2:
        left = samples[0::2]
        right = samples[1::2]
    else:
        raise ValueError("only mono and stereo WAV files are supported")
    if rate != RATE:
        count = frames * RATE // rate
        picks = [min(frames - 1, i * rate // RATE) for i in range(count)]
        left = array.array("h", [left[i] for i in picks])
        right = array.array("h", [right[i] for i in picks])
        frames = count
    out = array.array("h", bytes(frames * 4))
    out[0::2] = left[:frames]
    out[1::2] = right[:frames]
    return out


def _sample_from_pcm(pcm):
    import audiocore

    return audiocore.RawSample(pcm, sample_rate=RATE, channel_count=CHANNELS)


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
        if self._pcm is None:
            rate, channels, bits, body = _parse_wav(read_bytes(self.path))
            self._pcm = pcm_for_mixer(rate, channels, bits, body)
        return self._pcm

    def get_length(self):
        """Return the sound's length in seconds, or None for a compressed file."""
        if self._stream:
            return None
        return len(self._wav()) / (RATE * CHANNELS)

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
        """Play the sound; ``loops=-1`` repeats it until `stop`."""
        if not engine.ensure():
            return
        self._voice = engine.play(self._sample(), loop=bool(loops), level=self._volume)

    def stop(self):
        """Stop it if it is playing."""
        if self._voice is not None and engine.mixer is not None:
            engine.mixer.voice[self._voice].stop()
        self._voice = None


def open_stream(path):
    """Open an Ogg Vorbis or MP3 file as a mixer sample; it must be 44100 Hz stereo."""
    lower = path.lower()
    if lower.endswith(".ogg"):
        import audiovorbis

        sample = audiovorbis.VorbisDecoder(path)
    elif lower.endswith(".mp3"):
        import audiomp3

        sample = audiomp3.MP3Decoder(path)
    else:
        raise ValueError("can't play %s" % path)
    if sample.sample_rate != RATE or sample.channel_count != CHANNELS:
        raise ValueError(
            "%s is %d Hz with %d channels; gamekit plays %d Hz stereo"
            % (path, sample.sample_rate, sample.channel_count, RATE)
        )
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
            hz = note_hz(pitch)
            frames = max(1, int(RATE * duration))
            fade = min(frames // 2, RATE // 200)
            pcm = array.array("h", bytes(frames * 4))
            two_pi_over = 2 * math.pi * hz / RATE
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

    def set_base(self, base):
        """Look for tracks in ``base/music``."""
        self._base = base

    def _find(self, name):
        from .resources import exists

        for ext in (".ogg", ".mp3", ".wav"):
            path = self._base + "/music/" + name + ext
            if exists(path):
                return path
        raise KeyError("No music found named %r in %s/music" % (name, self._base))

    def _start(self, name, loop):
        path = self._find(name)
        self.stop()
        self._name = name
        self._loop = loop
        self._paused = False
        self._fade = None
        self._elapsed = 0.0
        self._length = None
        if path.lower().endswith(".wav"):
            rate, channels, bits, body = _parse_wav(read_bytes(path))
            pcm = pcm_for_mixer(rate, channels, bits, body)
            self._length = len(pcm) / (RATE * CHANNELS)
            sample = None
            if engine.ensure():
                sample = _sample_from_pcm(pcm)
        else:
            sample = open_stream(path) if engine.ensure() else None
        if sample is not None:
            voice = engine.mixer.voice[MUSIC_VOICE]
            voice.level = self._volume
            voice.play(sample, loop=loop)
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
            engine.mixer.voice[MUSIC_VOICE].stop()
        self._name = None
        self._started = False
        self._paused = False
        self._fade = None

    def pause(self):
        """Hold the track where it is."""
        if self._name is not None and not self._paused:
            self._paused = True
            if engine.mixer is not None:
                engine.mixer.voice[MUSIC_VOICE].level = 0.0

    def unpause(self):
        """Carry on after `pause`."""
        if self._paused:
            self._paused = False
            if engine.mixer is not None:
                engine.mixer.voice[MUSIC_VOICE].level = self._volume

    def fadeout(self, seconds):
        """Fade the track to nothing over ``seconds``, then stop it."""
        if self._name is not None:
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
        if self._name is None:
            return False
        if self._fade is not None:
            self._fade[0] -= dt
            if self._fade[0] <= 0:
                self.stop()
                return False
            level = self._volume * self._fade[0] / self._fade[1]
            if engine.mixer is not None:
                engine.mixer.voice[MUSIC_VOICE].level = level
        if self._loop or self._paused:
            return False
        self._elapsed += dt
        if engine.mixer is not None:
            finished = not engine.mixer.voice[MUSIC_VOICE].playing
        else:
            finished = self._length is not None and self._elapsed >= self._length
        if finished:
            self._name = None
            self._started = False
            return True
        return False


sounds = Sounds()
music = Music()
tone = Tone()
