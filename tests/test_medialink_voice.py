# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""medialink's hands-free pieces: voice activity, an intercom that takes the
floor when someone speaks, one that only listens or only sends, and events
such as a doorbell's ring."""

import math
import random
import struct
import threading
import time
import unittest
from unittest import mock

import _env  # noqa: F401  (puts lib/ on sys.path)

import medialink
from medialink import codec, packet
from test_medialink import BackedUpSpeaker, FakeMic, FakeSpeaker, Format, Serve, pair, tone

try:
    import audioanalysis

    HAVE_FEATURES = hasattr(audioanalysis.Frontend(), "speaking")
except ImportError:
    HAVE_FEATURES = False

FRAME = 640  # 20 ms at 16 kHz, mono 16-bit


def hiss(samples, level=30, seed=1):
    rng = random.Random(seed)
    return struct.pack("<%dh" % samples, *(rng.randint(-level, level) for _ in range(samples)))


def frames(pcm):
    return [pcm[i:i + FRAME] for i in range(0, len(pcm), FRAME)]


def mix(*parts):
    """Sum 16-bit PCM of equal length."""
    count = len(parts[0]) // 2
    each = [struct.unpack("<%dh" % count, p) for p in parts]
    return struct.pack("<%dh" % count, *(max(-32767, min(32767, sum(v))) for v in zip(*each)))


def voice(seconds=1.2, level=600):
    """A made-up voice: pulses at a gliding pitch through two formants that
    move from vowel to vowel, in syllables 200 ms long."""
    rate = 16000
    count = int(seconds * rate)
    vowels = [(700, 1200), (300, 2300), (500, 900), (600, 1800), (350, 800), (650, 1500)]
    state = [[0.0, 0.0], [0.0, 0.0]]
    phase = 0.0
    out = []
    for i in range(count):
        t = i / rate
        phase += (120 + 25 * math.sin(2 * math.pi * 0.7 * t)) / rate
        pulse = 1.0 if phase >= 1.0 else 0.0
        phase -= int(phase)
        syllable = t / 0.2
        frac = syllable - int(syllable)
        a = vowels[int(syllable) % len(vowels)]
        b = vowels[(int(syllable) + 1) % len(vowels)]
        sample = 0.0
        for j in range(2):
            c = 2 * 0.97 * math.cos(2 * math.pi * (a[j] + (b[j] - a[j]) * frac) / rate)
            v = pulse + c * state[j][0] - 0.9409 * state[j][1]
            state[j][1] = state[j][0]
            state[j][0] = v
            sample += v / (j + 1)
        out.append(sample * math.sin(math.pi * frac) ** 0.5)
    scale = level / (sum(abs(v) for v in out) / count)
    return struct.pack("<%dh" % count, *(max(-32767, min(32767, int(v * scale))) for v in out))


def beeps(level=2000):
    """Three 300 ms beeps at 1 kHz, 200 ms apart, as an oven gives."""
    rate = 16000
    one = tone(rate * 3 // 10, freq=1000, level=level)
    gap = bytes(2 * rate // 5)
    return one + gap + one + gap + one + gap


def thud(level=4000, seed=2):
    """A door shutting: a low body that dies away in half a second, and a
    burst of noise at the start."""
    rate = 16000
    rng = random.Random(seed)
    count = rate
    out = []
    for i in range(count):
        t = i / rate
        body = math.sin(2 * math.pi * 80 * t) * math.exp(-t * 14)
        knock = (rng.random() - 0.5) * math.exp(-t * 60)
        out.append(int(level * (body + knock)))
    return struct.pack("<%dh" % count, *out)


class Level(unittest.TestCase):
    def test_only_a_monitor_keeps_extra_sound_with_the_level_gate(self):
        self.assertEqual(medialink.VoiceActivity(detector="level").onset_ms, 0)
        self.assertEqual(medialink.VoiceActivity(detector="level", speech_only=False).onset_ms, 400)

    def test_a_tone_s_level_is_its_mean_absolute_sample(self):
        # 8000 * 2 / pi: every eighth sample of a 1 kHz tone read 0.
        for freq in (250, 440, 1000, 2000, 3000):
            voice = medialink.VoiceActivity(detector="level")
            voice.feed(tone(FRAME // 2, freq=freq, level=8000))
            self.assertAlmostEqual(voice.level, 5093, delta=500, msg="%d Hz" % freq)

    def test_quiet_then_a_tone_then_quiet(self):
        voice = medialink.VoiceActivity(detector="level", hold_ms=50)
        self.assertEqual(voice.detector, "level")
        heard = [voice.feed(f) for f in frames(hiss(16000))]
        self.assertFalse(any(heard))
        heard = [voice.feed(f) for f in frames(tone(8000))]
        self.assertTrue(all(heard[1:]))
        time.sleep(0.06)
        self.assertFalse(voice.feed(hiss(320, seed=2)))

    def test_a_steady_noise_becomes_the_floor(self):
        voice = medialink.VoiceActivity(detector="level", hold_ms=0)
        loud = hiss(16000 * 5, level=3000)
        heard = [voice.feed(f) for f in frames(loud)]
        self.assertFalse(any(heard[-50:]))

    def a_microphone_starting_up(self, detector):
        """A microphone's first open after power-up, as the P4 board's ES7210
        gives it: 160 ms of one repeated sample, then 120 ms of zeros, then
        the room's hiss."""
        voice = medialink.VoiceActivity(detector=detector, hold_ms=1000)
        start = frames(struct.pack("<h", -37) * (16 * 160) + bytes(2 * 16 * 120))
        for frame in start:
            voice.feed(frame)
        return [voice.feed(f) for f in frames(hiss(16000 * 3, level=200, seed=7))]

    def test_digital_silence_is_not_the_rooms_quiet(self):
        self.assertFalse(any(self.a_microphone_starting_up("level")))

    @unittest.skipUnless(HAVE_FEATURES, "needs audioanalysis with voice activity")
    def test_digital_silence_is_not_the_rooms_quiet_to_audioanalysis(self):
        self.assertFalse(any(self.a_microphone_starting_up("audioanalysis")))

    def in_a_very_quiet_room(self, sound, speech_only=True):
        """A microphone that hears the room at a mean absolute sample of 4,
        then *sound* on top of the same hiss."""
        voice = medialink.VoiceActivity(detector="audioanalysis", hold_ms=50, speech_only=speech_only)
        for f in frames(hiss(16000 * 3, level=8)):
            voice.feed(f)
        room = hiss(len(sound) // 2, level=8, seed=5)
        mixed = struct.pack(
            "<%dh" % (len(sound) // 2),
            *(a + b for a, b in zip(struct.unpack("<%dh" % (len(room) // 2), room),
                                    struct.unpack("<%dh" % (len(sound) // 2), sound))),
        )
        return [voice.feed(f) for f in frames(mixed)]

    @unittest.skipUnless(HAVE_FEATURES, "needs audioanalysis with voice activity")
    def test_a_hum_in_the_hiss_is_not_speech_to_audioanalysis(self):
        # A 200 Hz hum about as loud as the hiss: the detector alone calls
        # half of it speech, though the level hardly moves.
        self.assertFalse(any(self.in_a_very_quiet_room(tone(16000 * 2, freq=200, level=5))))

    @unittest.skipUnless(HAVE_FEATURES, "needs audioanalysis with voice activity")
    def test_a_faint_sound_well_over_a_quiet_room_is_speech_to_audioanalysis(self):
        # A mean absolute sample of about 25: -62 dBFS, a voice across a room
        # to a quiet microphone.
        self.assertTrue(any(self.in_a_very_quiet_room(tone(16000, freq=400, level=40), speech_only=False)))

    @unittest.skipUnless(HAVE_FEATURES, "needs audioanalysis with voice activity")
    def test_a_long_sound_stays_speech_to_audioanalysis(self):
        # Four seconds of one note: the last frames still count, each heard
        # after the hold of the one before has run out.
        voice = medialink.VoiceActivity(detector="audioanalysis", hold_ms=50, speech_only=False)
        for f in frames(hiss(16000 * 3, level=8)):
            voice.feed(f)
        note = frames(tone(16000 * 4, freq=400, level=2000))
        for f in note[:-5]:
            voice.feed(f)
        heard = []
        for f in note[-5:]:
            time.sleep(0.06)
            heard.append(voice.feed(f))
        self.assertTrue(all(heard))

    @unittest.skipUnless(HAVE_FEATURES, "needs audioanalysis with voice activity")
    def test_audioanalysis_is_the_default_where_there_is_one(self):
        voice = medialink.VoiceActivity(hold_ms=0)
        self.assertEqual(voice.detector, "audioanalysis")
        heard = [voice.feed(f) for f in frames(hiss(16000))]
        self.assertFalse(any(heard))


@unittest.skipUnless(HAVE_FEATURES, "needs audioanalysis with voice activity")
class SpeechOnly(unittest.TestCase):
    """A turn starts on a voice, not on the room's beeps and thuds."""

    def heard(self, sound, speech_only=True):
        """What feed() says of each frame of *sound* over a room's hiss, on
        a clock that moves 20 ms a frame."""
        clock = [0]

        def ticks_ms():
            return clock[0]

        with mock.patch.object(medialink.voice, "ticks_ms", ticks_ms):
            voice = medialink.VoiceActivity(hold_ms=200, speech_only=speech_only)
            heard = []
            room = hiss(len(sound) // 2, level=40, seed=9)
            for i, f in enumerate(frames(hiss(16000 * 2, level=40)) + frames(mix(room, sound))):
                clock[0] += 20
                said = voice.feed(f)
                if i >= 100:
                    heard.append(said)
        return heard

    def test_a_voice_starts_a_turn(self):
        heard = self.heard(voice())
        self.assertTrue(any(heard))
        # Within the window the shape is judged over, and a little more.
        self.assertLess(heard.index(True) * 20, 400)

    def test_beeps_do_not(self):
        self.assertFalse(any(self.heard(beeps())))

    def test_a_thud_does_not(self):
        self.assertFalse(any(self.heard(thud())))

    def test_without_speech_only_a_beep_is_enough(self):
        self.assertTrue(any(self.heard(beeps(), speech_only=False)))

    def test_once_a_turn_has_started_a_beep_keeps_it(self):
        # The test is for starting a turn; the pauses between words, and
        # anything else, carry it on as before.
        heard = self.heard(voice(1.0) + beeps())
        self.assertTrue(all(heard[60:65]))  # the first beep, after the hold
        self.assertFalse(heard[-1])  # the last gap is longer than the hold

    def test_the_onset_covers_one_window_for_speech_and_two_for_all_sounds(self):
        self.assertEqual(medialink.VoiceActivity().onset_ms, 200)
        self.assertEqual(medialink.VoiceActivity(speech_only=False).onset_ms, 400)


class Events(unittest.TestCase):
    def test_an_event_arrives_once(self):
        network, a, b = pair()
        serve = Serve(b)
        try:
            a.connect("b")
            a.send_event("ring")
            a.send_event(b"\x01\x02")
        finally:
            serve.stop()
        self.assertEqual(b.events(), [b"ring", b"\x01\x02"])
        self.assertEqual(b.events(), [])

    def test_an_event_to_nobody_fails(self):
        network, a, b = pair()
        a.peer = "nobody"
        with self.assertRaises(medialink.PeerUnreachable):
            a.send_event("ring")


class HandsFree(unittest.TestCase):
    @unittest.skipUnless(HAVE_FEATURES, "needs audioanalysis with voice activity")
    def test_baby_monitor_sends_the_quiet_start_of_a_tone(self):
        self.check_quiet_start("audioanalysis", audioanalysis.STEP_MS)

    def test_baby_monitor_sends_the_quiet_start_with_the_level_gate(self):
        self.check_quiet_start("level", 0)

    def check_quiet_start(self, detector, tolerance_ms):
        fmt = Format(16000, 1)
        # Let the detector learn the room before the silence. The tone
        # starts below the level gate and grows loud enough 380 ms later.
        quiet = hiss(32000, level=8) + bytes(16000)
        burst = tone(16 * 380, freq=400, level=18) + tone(3200, freq=400)
        mic = FakeMic(fmt, quiet + burst)
        heard = FakeSpeaker(fmt)
        network, a, b = pair()
        voice = medialink.VoiceActivity(detector=detector, speech_only=False)
        sender = medialink.Intercom(a, mic, None, voice=voice, codec=codec.PCM16)
        listener = medialink.Intercom(b, None, heard)
        serve = Serve(b)
        try:
            a.connect("b")
            while not sender.talking and mic.at < len(mic.pcm):
                sender.service()
        finally:
            serve.stop()
        self.assertTrue(sender.talking)
        listener.service()
        while mic.at < len(mic.pcm):
            sender.service()
            listener.service()
        slice_bytes = 2 * fmt.rate * tolerance_ms // 1000
        self.assertLessEqual(len(burst) - len(heard.got), slice_bytes)
        self.assertTrue(heard.got.endswith(burst[slice_bytes:]))
        self.assertEqual(listener.stats["overflow"], 0)

    def test_listener_keeps_the_monitor_burst_and_the_speech_after_it(self):
        class Speaker(FakeSpeaker):
            def try_write(self, data):
                took = super().try_write(data[:self.room])
                self.room -= took
                return took

        network, a, b = pair()
        a.peer = "b"
        b.floor = medialink.LISTENING
        b._offset = 0
        speaker = Speaker(Format(16000, 1))
        listener = medialink.Intercom(b, None, speaker)
        sound = hiss(27 * 320) + voice(1.4)
        source = iter(frames(sound))
        now = 0

        def ticks_ms():
            return now

        with mock.patch.object(medialink.intercom, "ticks_ms", ticks_ms), mock.patch.object(
            medialink.link, "ticks_ms", ticks_ms
        ):
            # The speaker took 3072 bytes of the first 27 frames on a P4.
            # Another five frames arrived together, then two more.
            flags = packet.START
            for now, count, room in ((0, 27, 3072), (32, 5, 512), (48, 0, 512), (64, 2, 512)):
                for _ in range(count):
                    a.send_audio(next(source), flags=flags)
                    flags = 0
                speaker.room = room
                listener.service()
            # At one frame per 20 ms the backlog persists until catch-up
            # skips some of the quiet after the speech.
            for frame in list(source) + [bytes(FRAME)] * 160:
                now += 20
                a.send_audio(frame)
                speaker.room = FRAME
                listener.service()
        self.assertEqual(listener.stats["overflow"], 0)
        self.assertEqual(listener.stats["underruns"], 0)
        self.assertEqual(speaker.got[:len(sound)], sound)
        self.assertGreater(listener.stats["trimmed"], 0)
        self.assertLessEqual(listener.stats["latency_ms"], listener.target_ms + 2 * listener.frame_ms)

    def test_a_monitor_catches_up_in_the_quiet_after_a_long_sound(self):
        fmt = Format(16000, 1)
        sound = tone(16000 * 3)
        mic = FakeMic(fmt, hiss(16000) + sound + bytes(32000))
        speaker = BackedUpSpeaker(fmt, 540)
        network, a, b = pair()
        gate = medialink.VoiceActivity(detector="level", speech_only=False, hold_ms=3000)
        sender = medialink.Intercom(a, mic, None, voice=gate, codec=codec.PCM16)
        listener = medialink.Intercom(b, None, speaker)
        serve = Serve(b)
        try:
            a.connect("b")
            while not sender.talking and mic.at < len(mic.pcm):
                sender.service()
        finally:
            serve.stop()
        self.assertTrue(sender.talking)
        listener.service()
        now = medialink.ticks_ms()
        with mock.patch.object(medialink.intercom, "ticks_ms", lambda: now), mock.patch.object(
            medialink.voice, "ticks_ms", lambda: now
        ):
            while mic.at < len(mic.pcm):
                now += 20
                # The fake microphone has the whole recording ready. Read
                # only the frame that would have arrived on this tick.
                sender._capture_step()
                listener.service()
        self.assertGreater(listener.stats["trimmed"], 0)
        self.assertNotEqual(speaker.got.find(sound), -1)

    def test_speech_takes_the_floor_and_silence_gives_it_back(self):
        fmt = Format(16000, 1)
        # Half a second of room, half a second of "speech", two of room.
        sound = hiss(8000) + tone(8000) + hiss(32000, seed=3)
        network, a, b = pair()
        mic = FakeMic(fmt, sound)
        heard = FakeSpeaker(fmt)
        voice = medialink.VoiceActivity(detector="level", hold_ms=40)
        talker = medialink.Intercom(a, mic, FakeSpeaker(fmt), voice=voice, codec=codec.PCM16)
        listener = medialink.Intercom(b, None, heard, prebuffer=2)
        serve = Serve(b)
        a.connect("b")
        serve.stop()
        running = [True]

        def listen():
            while running[0]:
                listener.service()
                time.sleep(0.001)

        thread = threading.Thread(target=listen, daemon=True)
        thread.start()
        try:
            while mic.at < len(sound):
                talker.service()
                time.sleep(0.001)
            for _ in range(200):
                talker.service()
                time.sleep(0.001)
        finally:
            running[0] = False
            thread.join()
        self.assertEqual(talker.stats["voice_turns"], 1)
        self.assertFalse(talker.talking)
        self.assertEqual(a.floor, medialink.IDLE)
        self.assertEqual(listener.stats["spurts"], 1)
        # The tone arrived, from a little before it was first heard.
        self.assertIn(tone(8000)[:FRAME * 4], bytes(heard.got))

    def test_voice_none_during_a_turn_ends_it(self):
        # A doorbell stops listening hands-free while the visitor is still
        # speaking: the turn ends as a quiet spell would end it.
        fmt = Format(16000, 1)
        sound = hiss(8000) + tone(32000)
        network, a, b = pair()
        mic = FakeMic(fmt, sound)
        voice = medialink.VoiceActivity(detector="level", hold_ms=40)
        intercom = medialink.Intercom(a, mic, FakeSpeaker(fmt), voice=voice, codec=codec.PCM16)
        serve = Serve(b)
        a.connect("b")
        try:
            while not intercom.stats["voice_turns"] and mic.at < len(sound):
                intercom.service()
            self.assertEqual(intercom.stats["voice_turns"], 1)
            self.assertTrue(intercom.talking)
            intercom.voice = None
            for _ in range(20):
                intercom.service()
        finally:
            serve.stop()
        self.assertFalse(intercom.talking)
        self.assertEqual(a.floor, medialink.IDLE)
        # Nothing listens now, so the microphone is closed.
        self.assertFalse(intercom._mic_open)
        intercom.close()

    def test_a_microphone_that_wont_open_says_why_and_stops_listening(self):
        # A browser refused the microphone: service() doesn't raise, says
        # why in mic_error, and doesn't ask again on every step.
        fmt = Format(16000, 1)
        network, a, b = pair()
        mic = FakeMic(fmt, tone(8000))
        opens = []

        def refuse():
            opens.append(1)
            raise OSError("NotAllowedError: Permission denied")

        mic.open = refuse
        voice = medialink.VoiceActivity(detector="level", hold_ms=40)
        intercom = medialink.Intercom(a, mic, FakeSpeaker(fmt), voice=voice, codec=codec.PCM16)
        for _ in range(20):
            intercom.service()
        self.assertEqual(intercom.mic_error, "NotAllowedError: Permission denied")
        self.assertEqual(len(opens), 1)
        self.assertFalse(intercom.talking)
        intercom.close()

    def test_the_end_of_a_turn_plays_on_a_speaker_that_needs_servicing(self):
        # A computer's speaker takes a write into its own queue and moves it
        # on to the hardware only when written to again or serviced.
        fmt = Format(16000, 1)

        class HeldSpeaker(FakeSpeaker):
            def __init__(self, fmt):
                super().__init__(fmt)
                self.held = bytearray()

            def try_write(self, data):
                self.got += self.held
                self.held = bytearray(data)
                return len(data)

            def queued_size(self):
                return len(self.held)

            def service(self):
                self.got += self.held
                self.held = bytearray()

        network, a, b = pair()
        mic = FakeMic(fmt, tone(3200))
        heard = HeldSpeaker(fmt)
        sender = medialink.Intercom(a, mic, None, codec=codec.PCM16)
        listener = medialink.Intercom(b, None, heard, prebuffer=1)
        serve = Serve(b)
        a.connect("b")
        self.assertTrue(sender.press())
        serve.stop()
        while mic.at < 3200 * 2:
            sender.service()
            listener.service()
        sender.release()
        for _ in range(5):
            listener.service()
        # All of the turn played, and nothing waits in the speaker.
        self.assertEqual(bytes(heard.got)[:6400], tone(3200))
        self.assertEqual(heard.queued_size(), 0)
        sender.close()
        listener.close()

    def listen_after_a_click(self, **kwargs):
        """A side that has heard the room for a while opens its microphone
        again, as it does after each of the peer's turns, and the first
        frame is a click."""
        fmt = Format(16000, 1)
        click = struct.pack("<hh", 12000, -12000) * (FRAME // 4)
        sound = click + hiss(16000, seed=5)
        network, a, b = pair()
        voice = medialink.VoiceActivity(detector="level", hold_ms=40)
        for frame in frames(hiss(16000, seed=4)):
            voice.feed(frame)
        mic = FakeMic(fmt, sound)
        intercom = medialink.Intercom(a, mic, FakeSpeaker(fmt), voice=voice, codec=codec.PCM16, **kwargs)
        serve = Serve(b)
        a.connect("b")
        try:
            while mic.at < len(sound):
                intercom.service()
        finally:
            serve.stop()
        intercom.close()
        return intercom.stats["voice_turns"]

    def test_the_microphones_opening_click_is_not_speech(self):
        self.assertEqual(self.listen_after_a_click(), 0)
        # Without the settling time, the click takes a turn.
        self.assertEqual(self.listen_after_a_click(settle_ms=0), 1)

    def test_no_voice_means_no_microphone(self):
        fmt = Format(16000, 1)
        network, a, b = pair()
        mic = FakeMic(fmt, tone(1600))
        intercom = medialink.Intercom(a, mic, FakeSpeaker(fmt))
        for _ in range(5):
            intercom.service()
        self.assertEqual(mic.opened, 0)

    def test_a_listener_without_a_microphone_and_a_sender_without_a_speaker(self):
        fmt = Format(16000, 1)
        network, a, b = pair()
        mic = FakeMic(fmt, tone(3200))
        heard = FakeSpeaker(fmt)
        sender = medialink.Intercom(a, mic, None, codec=codec.PCM16)
        listener = medialink.Intercom(b, None, heard, prebuffer=1)
        serve = Serve(b)
        a.connect("b")
        self.assertTrue(sender.press())
        serve.stop()
        while mic.at < 3200 * 2:
            sender.service()
            listener.service()
        sender.release()
        for _ in range(5):
            sender.service()
            listener.service()
        # The turn plays out with a tenth of a second of silence after it.
        got = bytes(heard.got)
        self.assertEqual(got[:6400], tone(3200))
        self.assertEqual(got[6400:], bytes(len(got) - 6400))
        sender.close()
        listener.close()

    def test_a_chime_plays_and_holds_back_listening(self):
        fmt = Format(16000, 1)
        network, a, b = pair()
        mic = FakeMic(fmt, tone(3200))
        heard = FakeSpeaker(fmt)
        voice = medialink.VoiceActivity(detector="level")
        intercom = medialink.Intercom(a, mic, heard, voice=voice)
        intercom.play(b"\x01\x00" * 800)
        self.assertTrue(intercom._pending)
        intercom._listen_step()
        self.assertEqual(mic.opened, 0)  # the chime is still to play
        intercom.service()
        # The chime plays out with silence after it, like a turn.
        got = bytes(heard.got)
        self.assertEqual(got[:1600], b"\x01\x00" * 800)
        self.assertEqual(got[1600:], bytes(len(got) - 1600))
        intercom.service()
        self.assertEqual(mic.opened, 1)
        intercom.close()


if __name__ == "__main__":
    unittest.main()
