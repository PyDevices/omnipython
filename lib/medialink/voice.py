# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Is anyone speaking? Voice activity for a hands-free floor.

`VoiceActivity` takes the microphone's frames as they come and says
whether there is sound worth sending. `Intercom <medialink.Intercom>` uses one
to take the floor when someone starts to speak and give it back when they
stop, so nobody holds a button.

Where audiodsp's ``audioanalysis`` is built in (MicroPython firmware that
carries audiodsp, the unix port, and CPython with omnipython-audiodsp), it
decides: the speech detector beside its wake word features, which ignores
a fan or road noise that stays on. Elsewhere, CircuitPython among them, a
level gate stands in: a noise floor that follows the quiet, and sound
10 dB over it counts. The gate can't tell a voice from a door slamming;
the detector can, mostly.

Either way a frame counts for ``hold_ms`` after the last one that held
speech, so the pauses between words don't end a turn.

The detector takes any sound that comes and goes for speech: an oven's
beeps, a door shutting, a knock. In a hands-free intercom each of those took
the turn and held it for ``hold_ms``, and the other side's words in that time
were lost. So, with ``speech_only`` (the default), a turn starts only on a
sound that is shaped like a voice over 200 ms: one whose shape across the
bands keeps changing, as formants do from one sound of a word to the next,
and whose energy sits low, where a voice's pitch is. A beep holds one shape,
a thud fades without changing its shape, and a click is over too soon. Once
a turn has started, every sound the detector hears carries it on, as before.
An `Intercom <medialink.Intercom>` keeps an extra ``onset_ms`` of sound
while the detector decides. For speech, ``audioanalysis`` needs one window
(200 ms) and the level gate needs no extra time. With ``speech_only=False``,
both keep 400 ms because a sound can start quietly 380 ms before it trips
either gate.

The detector scores each slice against a floor of its own, and in a very
quiet room that floor is so low that a rise of 2 dB in the hiss can score as
speech: a P4X-EYE's microphone hears a quiet room at a mean absolute sample
of 5 to 11, and such a rise started a turn there. So a frame the detector
calls speech also has to be 10 dB over the room's level floor, as the level
gate asks, and its first second, when the same microphone clicks as
it opens, is never speech. A fixed level would do it too, but one over the
hiss of a quiet microphone is over a voice across the room as well.

Both learn the room's quiet from the first frames they hear, so a frame in
which every sample is the same is passed over: that is a microphone not yet
running, not a room. An ES7210 on a P4 board sends 100 to 280 ms of it the
first time it opens after power-up, and a detector that learned the quiet
from that took the room's own hiss for 3.4 s of speech.
"""

import array
import struct

from medialink._compat import ticks_diff, ticks_ms

# What the detector calls speech must also be this far over the room's level
# floor (10 dB), and over a level a quiet room's hiss doesn't reach.
_OVER_FLOOR = 3.16
_LEAST = 12


class VoiceActivity:
    """Feed it 16-bit PCM, a frame at a time; ``feed()`` says whether to send.

    ``rate`` and ``channels`` are the microphone's. ``hold_ms`` is how long
    a turn lasts after the last speech. ``detector`` picks
    ``"audioanalysis"`` or ``"level"``; by default the first there is.
    ``speech_only`` starts a turn only on a sound shaped like a voice, not a
    beep, a thud or a click; set it False to start one on any sound the
    detector hears, for a monitor that should send every sound.
    """

    def __init__(self, rate=16000, channels=1, *, hold_ms=600, detector=None, speech_only=True):
        self.rate = rate
        self.speech_only = speech_only
        self.channels = channels
        self.hold_ms = hold_ms
        self._frontend = None
        if detector in (None, "audioanalysis"):
            try:
                import audioanalysis

                frontend = audioanalysis.Frontend(slices=_WINDOW)
                frontend.speaking  # an audiodsp from before voice activity has none
                self._frontend = frontend
                self._features = array.array("b", bytes(audioanalysis.FEATURE_SIZE * _WINDOW))
                self._flags = bytearray(_WINDOW)
                self._shape = _Shape()
            except (ImportError, AttributeError):
                if detector is not None:
                    raise
        self.detector = "audioanalysis" if self._frontend is not None else "level"
        #: Extra sound to keep while the detector decides, in milliseconds.
        if speech_only:
            self.onset_ms = _WINDOW * _SLICE_MS if self._frontend is not None else 0
        else:
            self.onset_ms = _MONITOR_ONSET_MS
        self._floor = None
        self._quiet_limit = None
        #: True when the last frame fed holds sound a monitor's listener should
        #: play even while it catches up.
        self.keep = False
        self._warm = 0
        self._samples = 0
        self._heard = None
        #: The last frame's level, mean absolute sample, for a meter.
        self.level = 0

    @property
    def speaking(self):
        """True while speech was heard within ``hold_ms``."""
        return self._heard is not None and ticks_diff(ticks_ms(), self._heard) < self.hold_ms

    def feed(self, pcm):
        """Take a frame of signed 16-bit PCM. True while it is worth sending."""
        self.keep = False
        self.level = _level(pcm, self.channels)
        step = 2 * self.channels
        if bytes(pcm[step:]) == bytes(pcm[:-step]):
            # Digital silence, from a microphone still starting: not the room.
            return self.speaking
        if self._frontend is not None:
            # The detector hears every frame, so its own floor keeps
            # following the room. The level floor climbs only while the
            # detector hears no speech, so a long cry doesn't become the room.
            count = self._read_slices(pcm)
            flags = self._flags
            flagged = False
            for i in range(count):
                if flags[i]:
                    flagged = True
            self._follow_floor(rise=not flagged)
            settled = self._samples >= self.rate
            if not settled:
                self._samples += len(pcm) // step
            loud = settled and self.level > max(_LEAST, self._floor * _OVER_FLOOR)
            voiced = flagged and loud
            if self.speech_only:
                shape = self._shape
                if self.speaking:
                    # A turn starts only on a sound shaped like speech; once
                    # it has, the pauses between words don't end it, so
                    # there's nothing to judge until it does.
                    shape.clear()
                else:
                    for i in range(count):
                        shape.add(self._features, i * _BANDS, flags[i], loud)
                    if voiced:
                        voiced = shape.speech()
        else:
            self._follow_floor()
            voiced = self._voiced_level()
        if not self.speech_only:
            # Catch up in the quiet during the hold. Use the room level
            # when the turn began, before a steady sound raises the floor.
            if voiced and not self.speaking:
                self._quiet_limit = self._floor * _OVER_FLOOR
            self.keep = voiced or (self._quiet_limit is not None and self.level > self._quiet_limit)
        if voiced:
            self._heard = ticks_ms()
        return self.speaking

    def _read_slices(self, pcm):
        frontend = self._frontend
        frontend.feed(pcm, self.rate, self.channels)
        return frontend.readinto(self._features, self._flags)

    def _follow_floor(self, rise=True):
        level = self.level
        floor = self._floor
        # The floor drops to the quiet at once and climbs back slowly, so a
        # steady noise becomes the floor in a few seconds and a voice
        # doesn't.
        if floor is None or level < floor:
            floor = level
        elif rise:
            floor += (level - floor) / 200
        self._floor = floor

    def _voiced_level(self):
        level = self.level
        floor = self._floor
        self._warm += 1
        # The first few frames only learn the floor, as `audioanalysis.Frontend` does.
        if self._warm < 9:
            return False
        # 10 dB over the floor, and over a level near the quietest a
        # microphone gives, so hiss in a silent room isn't speech.
        return level > floor * 3.16 and level > 60

    def reset(self):
        """Forget the room: for a new microphone, or a new place."""
        if self._frontend is not None:
            self._frontend.reset()
            self._shape = _Shape()
        self._floor = None
        self._quiet_limit = None
        self.keep = False
        self._warm = 0
        self._samples = 0
        self._heard = None


# The speech test, over the detector's 10 ms slices of 40 mel bands.
_BANDS = 40
_SLICE_MS = 10
_WINDOW = 20  # slices a sound is judged over: 200 ms
_MONITOR_ONSET_MS = 2 * _WINDOW * _SLICE_MS
_FLAGGED = 12  # of them the detector must call speech
_LOUD = 4  # of those, over the level floor as well
_LAG = 3  # slices apart that a sound's shape is compared
_PAIRS = 6  # such pairs, both called speech, to judge the change by
_CHANGE = 30  # mean change of shape between them, in feature steps
_LOW_BANDS = 5  # the bands under about 350 Hz
_LOW = 24  # how far those stand over the rest, in feature steps


class _Shape:
    """The last 200 ms of a sound, as the speech test sees it.

    A voice moves: its formants change from one 30 ms slice to the next,
    and most of its energy sits low, where its pitch is. A beep holds one
    shape, a thud dies away without changing its shape, and a click is too
    short to count."""

    def __init__(self):
        self.rows = []  # each slice's (flagged, change, low, loud)
        self.prev = []  # the last _LAG slices' (flagged, mean, bands)

    def clear(self):
        self.rows = []
        self.prev = []

    def add(self, features, at, flagged, loud):
        bands = features[at:at + _BANDS]
        total = sum(bands)
        mean = total / _BANDS
        change = None
        if len(self.prev) == _LAG:
            was_flagged, was_mean, was = self.prev.pop(0)
            if flagged and was_flagged:
                # The shape only: a sound that grows or fades doesn't change it.
                d = mean - was_mean
                change = 0
                for i in range(_BANDS):
                    v = bands[i] - was[i] - d
                    change += v if v > 0 else -v
                change /= _BANDS
        self.prev.append((flagged, mean, bands))
        low = sum(bands[:_LOW_BANDS])
        low = low / _LOW_BANDS - (total - low) / (_BANDS - _LOW_BANDS)
        self.rows.append((flagged, change, low, flagged and loud))
        if len(self.rows) > _WINDOW:
            self.rows.pop(0)

    def speech(self):
        """True when the window holds speech."""
        on = [r for r in self.rows if r[0]]
        count = len(on)
        if count < _FLAGGED or sum(1 for r in on if r[3]) < _LOUD:
            return False
        changes = [r[1] for r in on if r[1] is not None]
        if len(changes) < _PAIRS:
            return False
        return sum(changes) / len(changes) >= _CHANGE and sum(r[2] for r in on) / count >= _LOW


def _level(pcm, channels):
    """The mean absolute value of a frame, from every seventh sample.

    Not every eighth: at 16 kHz that lands on the same two points of each
    cycle of a 1 kHz tone, and a loud one can read as silence."""
    count = len(pcm) // 2
    if not count:
        return 0
    step = 7 if count >= 64 else 1
    total = 0
    taken = 0
    for i in range(0, count, step):
        sample = struct.unpack_from("<h", pcm, i * 2)[0]
        total += sample if sample >= 0 else -sample
        taken += 1
    return total // taken
