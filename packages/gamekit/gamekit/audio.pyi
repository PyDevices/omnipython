# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
from _typeshed import Incomplete
from collections.abc import Callable

from audiodev import AudioFormat
from audiodev.sample_out import AudioOut

from .resources import Folder as Folder
from .resources import read_bytes as read_bytes

RATE: int
CHANNELS: int
VOICES: int
MUSIC_VOICE: int

class _Engine:
    """Owns the speaker and the mixer, and makes them on first use.

    Without a speaker, or with ``enabled`` set False, everything still keeps its state (what is
    playing, the volume) and makes no sound. ``error`` says why a speaker wasn't opened.
    """
    enabled: bool
    loop_buffer_ms: int
    """Milliseconds for looping files fed on the interpreter thread."""
    error: Exception | None
    _factory: Callable[[AudioFormat], AudioOut] | None
    out: Incomplete
    mixer: Incomplete
    def __init__(self) -> None: ...
    def ensure(self):
        """Open the speaker the first time a sound is played; return True if there is one."""
    def reset(self) -> None:
        """Close the speaker and forget it, so the next sound opens it again."""
    def service(self) -> None:
        """Keep the speaker fed, and start the next round of a compressed sound with loops left."""
    def play(self, sample, loop: bool = False, level: float = 1.0, again: Incomplete | None = None):
        """Play a sample on the next sound voice; return a token for `stop`, or None with no speaker."""
    def stop(self, token) -> None:
        """Stop the sound a `play` token names, unless its voice has since been given to another sound."""
    def start(self, index, sample, loop: bool = False) -> None:
        """Play ``sample`` on voice ``index``."""
    def halt(self, index) -> None:
        """Stop voice ``index`` and let go of what was feeding it."""

engine: Incomplete

def pcm_for_mixer(rate, channels, bits, body, target=None):
    """Convert PCM bytes to 16-bit stereo at ``target`` Hz, default the mixer's; returns an ``array('h')``."""

class Sound:
    """One sound. Get it from ``sounds.<name>`` and call `play`.

    Attributes:
        name (str): Its file name without the extension.
    """
    name: Incomplete
    path: Incomplete
    def __init__(self, name, path=None, pcm=None) -> None: ...
    def get_length(self):
        """Return the sound's length in seconds, or None for a compressed file."""
    def get_volume(self): ...
    def set_volume(self, volume) -> None:
        """Set the volume from 0.0 to 1.0, for the next `play`."""
    def play(self, loops: int = 0) -> None:
        """Play the sound; ``loops=-1`` repeats it until `stop`."""
    def stop(self) -> None:
        """Stop it if it is playing."""

def open_stream(path):
    """Open a 44100 Hz mono or stereo Ogg Vorbis or MP3 file as a mixer sample."""

class Sounds(Folder):
    """``sounds.<name>``: look a sound up in the ``sounds`` folder the first time it is used."""
    kind: str
    folder: str
    extensions: Incomplete

def note_hz(pitch):
    """Return the frequency of a note name such as ``"A4"``, ``"C#5"`` or ``"Bb3"``, or of a number of Hz."""

class Tone:
    """``tone.play("A4", 0.5)``: a sine note, made when asked for and kept for next time."""
    def __init__(self) -> None: ...
    def create(self, pitch, duration):
        """Return a `Sound` of a sine wave at ``pitch`` (a note name or Hz) lasting ``duration`` seconds."""
    def play(self, pitch, duration) -> None:
        """Play a note now."""

class Music:
    """``music.play("theme")``: one track at a time, from the ``music`` folder.

    Without a speaker the state still tracks (`is_playing`, `get_volume`), so a game behaves
    the same on a machine with no audio.
    """
    def __init__(self) -> None: ...
    def set_base(self, base) -> None:
        """Look for tracks in ``base/music``."""
    def forget(self) -> None:
        """Clear the last track's path and timing after it has stopped."""
    def play(self, name) -> None:
        """Play a track from the start and repeat it."""
    def play_once(self, name) -> None:
        """Play a track once; the game's ``on_music_end`` is called when it finishes."""
    def stop(self) -> None:
        """Stop the track."""
    def pause(self) -> None:
        """Hold the track where it is."""
    def unpause(self) -> None:
        """Carry on after `pause`."""
    def fadeout(self, seconds) -> None:
        """Fade the track to nothing over ``seconds``, then stop it."""
    def set_volume(self, volume) -> None:
        """Set the volume from 0.0 to 1.0."""
    def get_volume(self): ...
    def is_playing(self, name=None):
        """Say whether a track is playing, or whether this one is."""
    def tick(self, dt):
        """Step fades and notice a track ending. Returns True once when a track has just finished."""

sounds: Incomplete
music: Incomplete
tone: Incomplete
