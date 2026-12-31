# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

import asyncio
from pathlib import Path
from types import SimpleNamespace
import sys
import unittest
from unittest import mock

_TESTS = Path(__file__).resolve().parent
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))
import _env  # noqa: E402, F401

import struct  # noqa: E402

import audiodev  # noqa: E402
from audiodev import (
    AudioCapability,  # noqa: E402
    AudioFormat,
    AudioSession,
    AudioFactory,
    negotiate,
    PCMInput,
    PCMOutput,
    ToneOutput,
    adapt_channels,
    adapt_input_channels,
    pace_output,
)
from audiodev.i2s_audio import I2SPCMInput, I2SPCMOutput  # noqa: E402
from audiodev.pwm_tone import PWMToneOutput  # noqa: E402


class FakePCMOutput(PCMOutput):
    def __init__(self, fmt, *, partial=None, **kwargs):
        super().__init__(fmt, **kwargs)
        self.data = bytearray()
        self.partial = partial
        self.open_count = 0
        self.close_count = 0
        self.drained = False

    def _open(self):
        self.open_count += 1

    def _write(self, buf):
        count = len(buf) if self.partial is None else min(self.partial, len(buf))
        self.data.extend(buf[:count])
        return count

    async def _awrite(self, buf):
        await asyncio.sleep(0)
        return self._write(buf)

    def _drain(self):
        self.drained = True

    async def _adrain(self):
        await asyncio.sleep(0)
        self.drained = True

    def _close(self):
        self.close_count += 1


class FakePCMInput(PCMInput):
    def __init__(self, fmt, data, **kwargs):
        super().__init__(fmt, **kwargs)
        self._source = bytes(data)
        self.closed = False

    def _readinto(self, buf):
        count = min(len(buf), len(self._source))
        buf[:count] = self._source[:count]
        return count

    async def _areadinto(self, buf):
        await asyncio.sleep(0)
        return self._readinto(buf)

    def _close(self):
        self.closed = True


class FakeTone:
    def __init__(self):
        self.frequency = None
        self.level = None
        self.stopped = False

    def play(self, frequency, level):
        self.frequency = frequency
        self.level = level
        self.stopped = False

    def stop(self):
        self.stopped = True

    def close(self):
        pass


class AudioFormatTests(unittest.TestCase):
    def test_format(self):
        fmt = AudioFormat(16000, 2, 16)
        self.assertEqual(fmt.frame_size, 4)
        self.assertEqual(fmt, AudioFormat(16000, 2, 16))

    def test_invalid_format(self):
        with self.assertRaises(ValueError):
            AudioFormat(0, 2, 16)
        with self.assertRaises(ValueError):
            AudioFormat(16000, 2, 24)


class PCMOutputTests(unittest.TestCase):
    def setUp(self):
        self.fmt = AudioFormat(16000, 1, 16)

    def test_partial_writes_and_lifecycle(self):
        output = FakePCMOutput(self.fmt, partial=2)
        self.assertEqual(output.write(b"\x01\x00\x02\x00"), 4)
        self.assertEqual(output.data, b"\x01\x00\x02\x00")
        output.open()
        self.assertEqual(output.open_count, 1)
        output.close()
        output.close()
        self.assertEqual(output.close_count, 1)

    def test_software_volume_and_mute(self):
        output = FakePCMOutput(self.fmt)
        output.set_volume(50)
        output.write((1000).to_bytes(2, "little", signed=True))
        self.assertEqual(int.from_bytes(output.data, "little", signed=True), 500)
        output.data.clear()
        output.mute()
        output.write((1000).to_bytes(2, "little", signed=True))
        self.assertEqual(output.data, b"\0\0")
        self.assertEqual(output.volume, 50)

    def test_hardware_controls(self):
        calls = []
        output = FakePCMOutput(
            self.fmt,
            set_hardware_volume=lambda value: calls.append(("volume", value)),
            set_hardware_mute=lambda value: calls.append(("mute", value)),
        )
        output.set_volume(30)
        output.open()
        output.mute(True)
        self.assertIn(("volume", 30), calls)
        self.assertIn(("mute", True), calls)

    def test_frame_validation(self):
        with self.assertRaises(ValueError):
            FakePCMOutput(self.fmt).write(b"x")

    def test_queue_helpers_exist_on_the_device(self):
        output = FakePCMOutput(self.fmt)
        self.assertEqual(output.service(), None)
        self.assertEqual(output.queued_size(), 0)
        self.assertFalse(output.is_active())
        self.assertEqual(output.clear(), None)

    def test_async_output(self):
        async def run():
            output = FakePCMOutput(self.fmt, partial=1)
            self.assertEqual(await output.awrite(b"\x01\x00"), 2)
            self.assertEqual(output.data, b"\x01\x00")
            await output.adrain()
            self.assertTrue(output.drained)

        asyncio.run(run())


class PCMInputTests(unittest.TestCase):
    def setUp(self):
        self.fmt = AudioFormat(16000, 1, 16)

    def test_capture_gain_and_mute(self):
        source = (1000).to_bytes(2, "little", signed=True)
        capture = FakePCMInput(self.fmt, source)
        capture.set_gain(50)
        buf = bytearray(2)
        self.assertEqual(capture.readinto(buf), 2)
        self.assertEqual(int.from_bytes(buf, "little", signed=True), 500)
        capture.mute()
        capture.readinto(buf)
        self.assertEqual(buf, b"\0\0")

    def test_async_capture(self):
        async def run():
            capture = FakePCMInput(self.fmt, b"\x01\0")
            buf = bytearray(2)
            self.assertEqual(await capture.areadinto(buf), 2)
            self.assertEqual(buf, b"\x01\0")

        asyncio.run(run())


class SessionTests(unittest.TestCase):
    def test_half_duplex_conflict_and_shared_codec(self):
        codec = object()
        session = AudioSession(lambda: codec, duplex=False)
        output = FakePCMOutput(AudioFormat(16000, 1, 16), session=session)
        capture = FakePCMInput(AudioFormat(16000, 1, 16), b"\0\0", session=session)
        output.open()
        self.assertIs(output.codec, codec)
        with self.assertRaises(OSError):
            capture.open()
        output.close()
        capture.open()
        self.assertIs(capture.codec, codec)


class FakeI2S:
    def __init__(self):
        self.written = bytearray()
        self.closed = False

    def write(self, data):
        self.written.extend(data)
        return len(data)

    def readinto(self, buf):
        buf[:] = b"\x01\x00" * (len(buf) // 2)
        return len(buf)

    def deinit(self):
        self.closed = True


class I2SAdapterTests(unittest.TestCase):
    def test_output_and_input_wrap_machine_i2s(self):
        # queued_size() is a byte-clock on ticks_ms(). At 16 kHz mono 16-bit
        # one millisecond is 32 bytes, so a real clock that ticks between the
        # write and the read reports the 4-byte write as already played. Hold
        # the clock still and move it by hand.
        from audiodev import i2s_audio

        clock = _FakeClock()
        patcher = mock.patch.object(i2s_audio, "ticks_ms", clock.ms)
        patcher.start()
        self.addCleanup(patcher.stop)

        fmt = AudioFormat(16000, 1, 16)
        i2s = FakeI2S()
        out = I2SPCMOutput(i2s, fmt)
        self.assertIsInstance(out, PCMOutput)
        self.assertEqual(out.write(b"\x02\x00\x03\x00"), 4)
        self.assertEqual(bytes(i2s.written), b"\x02\x00\x03\x00")
        self.assertEqual(out.service(), None)
        # queued_size() used to be inherited as a constant 0, because
        # machine.I2S cannot report its own ring fill. That was not a fact
        # about the queue but a missing measurement, and it silently disabled
        # the sample pump's backpressure entirely: every service rendered its
        # full catch-up allowance and paid for it inside blocking writes at
        # realtime speed (88-160 ms per service on the ESP32-P4). 5f52477
        # replaced it with a software byte-clock -- bytes written minus
        # rate x elapsed -- because DMA consumption is exactly realtime. So
        # the queue now reports what was actually written, and asserting 0
        # here would be re-asserting the absent measurement.
        self.assertEqual(out.queued_size(), 4)
        clock.advance(1)
        self.assertEqual(out.queued_size(), 0)
        out.close()
        self.assertTrue(i2s.closed)

        capture = FakeI2S()
        inp = I2SPCMInput(capture, fmt)
        self.assertIsInstance(inp, PCMInput)
        buf = bytearray(2)
        self.assertEqual(inp.readinto(buf), 2)
        inp.close()
        self.assertTrue(capture.closed)

    def test_an_i2s_without_a_master_clock_says_what_the_board_needs(self):
        # MicroPython's own machine.I2S takes no mck, and says only that.
        def stock_i2s():
            raise TypeError("extra keyword arguments given")

        fmt = AudioFormat(16000, 1, 16)
        for device in (I2SPCMOutput(stock_i2s, fmt), I2SPCMInput(stock_i2s, fmt)):
            with self.assertRaisesRegex(TypeError, "master clock .mck., which OmniPython firmware"):
                device.open()

    def test_any_other_type_error_from_i2s_is_left_alone(self):
        def broken_i2s():
            raise TypeError("can't convert str to int")

        with self.assertRaisesRegex(TypeError, "^can't convert str to int$"):
            I2SPCMOutput(broken_i2s, AudioFormat(16000, 1, 16)).open()

    def _full_queue_i2s(self, zeros, accept=None):
        class QueueFullI2S(FakeI2S):
            def __init__(self):
                super().__init__()
                self.zeros = zeros

            def write(self, data):
                if self.zeros is None or self.zeros > 0:
                    if self.zeros:
                        self.zeros -= 1
                    return None
                return super().write(data if accept is None else data[:accept])

        return QueueFullI2S()

    def _count_pauses(self):
        import audiodev

        pauses = []
        patcher = mock.patch.object(audiodev, "_pace_sleep_ms", pauses.append)
        patcher.start()
        self.addCleanup(patcher.stop)
        return pauses

    def test_write_waits_out_a_full_dma_queue(self):
        pauses = self._count_pauses()
        i2s = self._full_queue_i2s(3, accept=2)
        out = I2SPCMOutput(i2s, AudioFormat(16000, 1, 16))
        self.assertEqual(out.write(b"\x01\x00\x02\x00\x03\x00"), 6)
        self.assertEqual(bytes(i2s.written), b"\x01\x00\x02\x00\x03\x00")
        self.assertGreaterEqual(len(pauses), 3)
        self.assertLessEqual(max(pauses), 2)

    def test_write_raises_when_the_stream_never_moves(self):
        pauses = self._count_pauses()
        out = I2SPCMOutput(self._full_queue_i2s(None), AudioFormat(16000, 1, 16))
        with self.assertRaisesRegex(OSError, "no write progress"):
            out.write(b"\x01\x00")
        self.assertEqual(len(pauses), 1000)

    def test_host_zero_byte_write_sleeps_then_raises(self):
        # CPython has no time.sleep_ms: the fallback must really sleep, not be None.
        slept = []
        out = I2SPCMOutput(self._full_queue_i2s(None), AudioFormat(16000, 1, 16))
        with mock.patch.object(audiodev, "_sleep", slept.append):
            with self.assertRaisesRegex(OSError, "no write progress"):
                out.write(b"\x01\x00")
        self.assertEqual(1000, len(slept))
        self.assertEqual({0.002}, set(slept))

    def test_lost_bytes_counts_the_silence_a_late_write_leaves(self):
        from audiodev import i2s_audio

        clock = _FakeClock()
        patcher = mock.patch.object(i2s_audio, "ticks_ms", clock.ms)
        patcher.start()
        self.addCleanup(patcher.stop)
        # 16 kHz mono 16-bit is 32 bytes a millisecond.
        out = I2SPCMOutput(FakeI2S(), AudioFormat(16000, 1, 16))
        self.assertEqual(0, out.lost_bytes)
        out.write(bytes(320))  # 10 ms queued
        clock.advance(10)
        out.write(bytes(320))  # on time: the ring just emptied
        self.assertEqual(0, out.lost_bytes)
        clock.advance(30)  # 10 ms of audio, then 20 ms of silence
        out.write(bytes(320))
        self.assertEqual(640, out.lost_bytes)
        self.assertEqual(320, out.queued_size())
        # Reading the queue never counts: the stream may simply have ended.
        clock.advance(25)
        out.queued_size()
        out.queued_size()
        self.assertEqual(640, out.lost_bytes)
        # A write after that gap is a pause in a running stream: 15 ms silent.
        out.write(bytes(320))
        self.assertEqual(640 + 480, out.lost_bytes)

    def test_lost_bytes_ignores_the_quiet_after_drain(self):
        from audiodev import i2s_audio

        clock, _ = self._drain_rig(None)
        out = I2SPCMOutput(FakeI2S(), AudioFormat(16000, 1, 16))
        out.write(bytes(320))
        clock.advance(500)
        out.drain()
        clock.advance(500)
        out.write(bytes(320))  # a new stream: nothing was lost
        self.assertEqual(0, out.lost_bytes)
        self.assertEqual(320, out.queued_size())

    def test_pace_output_reports_its_inner_outputs_lost_bytes(self):
        fmt = AudioFormat(16000, 1, 16)
        inner = FakePCMOutput(fmt)
        pace = pace_output(inner)
        self.assertEqual(0, pace.lost_bytes)
        inner.lost_bytes = 640
        self.assertEqual(640, pace.lost_bytes)

    def _drain_rig(self, fmt):
        from audiodev import i2s_audio

        clock = _FakeClock()
        sleeps = []

        def sleep_ms(ms):
            sleeps.append(ms)
            clock.advance(ms)

        for name, value in (("ticks_ms", clock.ms), ("_pace_sleep_ms", sleep_ms)):
            patcher = mock.patch.object(i2s_audio, name, value, create=True)
            patcher.start()
            self.addCleanup(patcher.stop)
        return clock, sleeps

    def test_drain_waits_for_the_byte_clock(self):
        clock, sleeps = self._drain_rig(None)
        out = I2SPCMOutput(FakeI2S(), AudioFormat(16000, 1, 16))
        out.write(bytes(3200))  # 100 ms queued
        out.drain()
        self.assertGreaterEqual(clock.now, 100)
        self.assertLess(clock.now, 120)
        self.assertEqual([100], sleeps)
        self.assertEqual(0, out.queued_size())
        out.write(bytes(320))  # a new stream: drain ended the old one
        self.assertEqual(0, out.lost_bytes)

    def test_drain_does_not_wait_once_the_ring_has_played(self):
        clock, sleeps = self._drain_rig(None)
        out = I2SPCMOutput(FakeI2S(), AudioFormat(16000, 1, 16))
        out.write(bytes(320))
        clock.advance(50)
        out.drain()
        self.assertEqual([0], sleeps)

    def test_drain_sleeps_once_for_at_most_what_is_queued(self):
        from audiodev import i2s_audio

        sleeps = []
        for name, value in (("ticks_ms", lambda: 0), ("_pace_sleep_ms", sleeps.append)):
            patcher = mock.patch.object(i2s_audio, name, value, create=True)
            patcher.start()
            self.addCleanup(patcher.stop)
        out = I2SPCMOutput(FakeI2S(), AudioFormat(16000, 1, 16))
        out.write(bytes(320))
        out.drain()
        self.assertEqual([10], sleeps)  # one sleep, as long as the 320 queued bytes

    def test_close_does_not_wait_for_the_ring(self):
        clock, sleeps = self._drain_rig(None)
        out = I2SPCMOutput(FakeI2S(), AudioFormat(16000, 1, 16))
        out.write(bytes(3200))
        out.close()
        self.assertEqual([], sleeps)

    def test_pace_output_drain_flushes_its_stash_then_drains_the_inner(self):
        fmt = AudioFormat(16000, 1, 16)
        room = [64]

        class Tight(FakePCMOutput):
            def try_write(self, buf):
                count = min(room[0], len(buf))
                self.data.extend(buf[:count])
                return count

            def drain(self):
                self.drained_with = len(self.data)
                return super().drain()

        inner = Tight(fmt)
        pace = pace_output(inner, queue_ms=100)
        pace.write(bytes(range(256)) * 4)  # 1024 bytes: 64 reach the device
        self.assertLess(len(inner.data), 1024)

        def sleep_ms(ms):
            room[0] = 400  # the device frees room as time passes

        with mock.patch.object(audiodev, "_pace_sleep_ms", sleep_ms):
            pace.drain()
        self.assertEqual(1024, len(inner.data))
        self.assertEqual(1024, inner.drained_with)
        self.assertEqual(0, pace.queued_size() - inner.queued_size())

    def test_pace_output_drain_raises_when_the_stash_never_drains(self):
        class Stuck(FakePCMOutput):
            def try_write(self, buf):
                return 0

            def drain(self):
                raise AssertionError("drained with audio still stashed")

        pace = pace_output(Stuck(AudioFormat(16000, 1, 16)), queue_ms=100)
        pace._offer(bytes(320))
        sleeps = []
        with mock.patch.object(audiodev, "_pace_sleep_ms", sleeps.append):
            with self.assertRaises(OSError):
                pace.drain()
        self.assertEqual(1000, len(sleeps))

    def test_pace_output_drain_over_i2s_waits_for_the_tail(self):
        clock, sleeps = self._drain_rig(None)
        pace = pace_output(I2SPCMOutput(FakeI2S(), AudioFormat(16000, 1, 16)), queue_ms=100)
        pace.write(bytes(3200))
        pace.drain()
        self.assertGreaterEqual(clock.now, 100)

    def test_adrain_waits_the_same_way(self):
        clock, sleeps = self._drain_rig(None)
        out = I2SPCMOutput(FakeI2S(), AudioFormat(16000, 1, 16))
        out.write(bytes(3200))
        asyncio.run(out.adrain())
        self.assertGreaterEqual(clock.now, 100)

    def test_drain_through_pace_output_ends_the_counters_stream(self):
        clock, _ = self._drain_rig(None)
        pace = pace_output(I2SPCMOutput(FakeI2S(), AudioFormat(16000, 1, 16)))
        pace.write(bytes(320))
        clock.advance(500)
        pace.drain()
        clock.advance(500)
        pace.write(bytes(320))
        self.assertEqual(0, pace.lost_bytes)

    def test_awrite_counts_the_silence_a_late_write_leaves(self):
        from audiodev import i2s_audio

        class Stream:
            def __init__(self, dev):
                pass

            def write(self, buf):
                pass

            async def drain(self):
                pass

        clock, _ = self._drain_rig(None)
        out = I2SPCMOutput(FakeI2S(), AudioFormat(16000, 1, 16))
        out.write(bytes(320))
        clock.advance(1000)  # 10 ms of audio, then 990 ms of silence
        fake_sys = SimpleNamespace(implementation=SimpleNamespace(name="micropython"))
        with mock.patch.object(i2s_audio, "sys", fake_sys), mock.patch.object(
            i2s_audio.asyncio, "StreamWriter", Stream, create=True
        ):
            asyncio.run(out.awrite(bytes(3200)))
        self.assertEqual(31680, out.lost_bytes)
        self.assertEqual(3200, out.queued_size())

    def test_none_write_is_zero_bytes_not_a_full_buffer(self):
        class NoneI2S(FakeI2S):
            def write(self, data):
                return None

        fmt = AudioFormat(16000, 1, 16)
        out = I2SPCMOutput(NoneI2S(), fmt)
        out.open()
        self.assertEqual(0, out.try_write(b"\x02\x00\x03\x00"))
        self.assertEqual(0, out.queued_size())
        out.close()


class FakeSample:
    """Minimal audiosample-shaped fake: a fixed list of PCM chunks, replayable
    via reset(). Stands in for a synthio.Synthesizer/audiomixer.Mixer/
    audiocore.RawSample for AudioOut's own logic tests -- see
    tests/test_audio_playback_golden.py for the real-usermod version."""

    def __init__(self, chunks, *, bits_per_sample=16, channel_count=1):
        self.bits_per_sample = bits_per_sample
        self.channel_count = channel_count
        self._chunks = [bytes(c) for c in chunks]
        self._pos = 0

    def reset(self):
        self._pos = 0

    def next_chunk(self):
        if self._pos >= len(self._chunks):
            return None
        chunk = self._chunks[self._pos]
        self._pos += 1
        return chunk


class FakeAudiocore:
    """Stands in for the ``audiocore`` usermod. Injected as ``sys.modules
    ["audiocore"]`` so AudioOut's ``import audiocore`` (deferred to
    play()/service(), per its module docstring) finds this instead of
    needing the real usermod."""

    GET_BUFFER_DONE = 0
    GET_BUFFER_MORE_DATA = 1
    GET_BUFFER_ERROR = 2

    def __init__(self):
        self.reset_calls = 0

    def get_buffer(self, sample):
        chunk = sample.next_chunk()
        if chunk is None:
            return (self.GET_BUFFER_DONE, b"")
        more = sample._pos < len(sample._chunks)
        return (self.GET_BUFFER_MORE_DATA if more else self.GET_BUFFER_DONE, chunk)

    def reset_buffer(self, sample):
        sample.reset()
        self.reset_calls += 1


class _FakeClock:
    """Manually-advanced ticks_ms()/ticks_diff(), so tests control AudioOut's
    lookahead schedule instead of depending on real wall-clock timing."""

    def __init__(self):
        self.now = 0

    def ms(self):
        return self.now

    def diff(self, a, b):
        return a - b

    def advance(self, ms):
        self.now += ms


class _EspI2S:
    """An ESP32 ``machine.I2S`` transmitter, as ESP-IDF 5.5 and MicroPython v1.29.0 build it.

    The channel is enabled when the object is made and plays its DMA ring from
    that moment: ``ibuf // (256 * frame)`` buffers of 256 frames, silent until
    written. A buffer is free to write once it has been played
    (``i2s_dma_tx_callback`` pushes it on ``msg_queue``, which holds one fewer
    than the ring); ``write()`` takes the oldest free one, and returns what
    fits. ``sound_ends`` is when the last byte written will have played.
    """

    def __init__(self, clock, rate, frame, ibuf):
        self._clock = clock
        self._rate = rate
        self._frame = frame
        self._size = 256 * frame
        self._count = max(ibuf // self._size, 2)
        self._ibuf = self._count * self._size
        self._period = 256000.0 / rate  # ms one buffer plays
        self._enabled = clock.now
        self._free = []
        self._played = 0
        self._current = None
        self._fill = 0
        self._spans = []  # (starts, ends) of every run of written bytes, in ms
        self.sound_ends = None

    def __repr__(self):
        return "I2S(id=0,\nsck=Pin(36),\nws=Pin(35),\nsd=Pin(37),\nmode=1,\nbits=16, format=1,\nrate=%d, ibuf=%d)" % (
            self._rate,
            self._ibuf,
        )

    def _recycle(self):
        done = int((self._clock.now - self._enabled) // self._period)
        while self._played < done:
            if len(self._free) >= self._count - 1:
                self._free.pop(0)
            self._free.append(self._played)
            self._played += 1

    def write(self, data):
        self._recycle()
        taken = 0
        while taken < len(data):
            nearly_full = self._count - 1 - len(self._free) <= 1
            if self._current is None or self._fill == self._size or nearly_full:
                if not self._free:
                    break
                self._current = self._free.pop(0)
                self._fill = 0
            room = min(self._size - self._fill, len(data) - taken)
            plays = self._enabled + (self._current + self._count) * self._period
            starts = plays + self._fill * 1000.0 / (self._rate * self._frame)
            ends = starts + room * 1000.0 / (self._rate * self._frame)
            if self._spans and abs(self._spans[-1][1] - starts) < 1e-6:
                self._spans[-1] = (self._spans[-1][0], ends)
            else:
                self._spans.append((starts, ends))
            self._fill += room
            taken += room
            self.sound_ends = ends
        return taken or None

    def deinit(self):
        pass

    def silence_before_last_run(self):
        """ms of quiet between the last two runs of sound."""
        return self._spans[-1][0] - self._spans[-2][1]


class I2SRingLagTests(unittest.TestCase):
    """omnipython#1787: on an ESP32 the DAC plays a write later than the byte clock thinks."""

    RATE = 22050
    OPEN_MS = 125  # what `open()` took on the WT32-SC01 Plus, with the channel enabled at its start

    def setUp(self):
        from audiodev import i2s_audio

        self.clock = _FakeClock()
        self.ring = None

        def advance(ms):
            self.clock.advance(ms)

        patches = (
            mock.patch.object(i2s_audio, "ticks_ms", self.clock.ms),
            mock.patch.object(i2s_audio, "_pace_sleep_ms", advance, create=True),
            mock.patch.object(audiodev, "_pace_sleep_ms", advance),
            mock.patch.object(sys, "platform", "esp32"),
        )
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

    def _output(self, rate=None, ibuf=8192, open_ms=None):
        rate = rate or self.RATE
        open_ms = self.OPEN_MS if open_ms is None else open_ms

        def make():
            self.ring = _EspI2S(self.clock, rate, 2, ibuf)
            self.clock.advance(open_ms)
            return self.ring

        return I2SPCMOutput(make, AudioFormat(rate, 1, 16))

    def _left_ms(self):
        return self.ring.sound_ends - self.clock.now

    def test_queued_size_counts_the_silence_the_ring_plays_first(self):
        out = self._output()
        out.write(bytes(self.RATE * 2))  # one second
        queued_ms = out.queued_size() * 1000 // (self.RATE * 2)
        self.assertAlmostEqual(self._left_ms(), queued_ms, delta=15)

    def test_drain_waits_until_the_last_byte_has_played(self):
        out = self._output()
        out.write(bytes(self.RATE * 2 * 2))  # two seconds
        out.drain()
        self.assertGreaterEqual(self._left_ms(), -15)
        self.assertLessEqual(self._left_ms(), 15)

    def test_ring_size_follows_ibuf_and_rate(self):
        for rate, ibuf in ((24000, 20000), (22050, 4096), (16000, 8192)):
            with self.subTest(rate=rate, ibuf=ibuf):
                self.setUp()
                out = self._output(rate=rate, ibuf=ibuf)
                out.write(bytes(rate * 2))
                out.drain()
                self.assertAlmostEqual(0, self._left_ms(), delta=15)

    def test_a_late_first_write_waits_only_for_the_next_buffer(self):
        out = self._output(open_ms=0)
        self.clock.advance(1500)  # every buffer is free by now
        out.write(bytes(self.RATE * 2))
        queued_ms = out.queued_size() * 1000 // (self.RATE * 2)
        self.assertAlmostEqual(self._left_ms(), queued_ms, delta=15)

    def test_lost_bytes_counts_the_gap_the_dac_plays(self):
        out = self._output()
        out.write(bytes(self.RATE * 2))
        self.clock.advance(300)
        out.write(bytes(self.RATE))
        heard_ms = self.ring.silence_before_last_run()
        counted_ms = out.lost_bytes * 1000 // (self.RATE * 2)
        self.assertGreater(heard_ms, 0)
        self.assertAlmostEqual(heard_ms, counted_ms, delta=25)

    def test_other_ports_keep_the_plain_byte_clock(self):
        with mock.patch.object(sys, "platform", "rp2"):
            ring = _EspI2S(self.clock, self.RATE, 2, 8192)
            ring.write = lambda data: len(data)  # a port whose write just takes it
            out = I2SPCMOutput(ring, AudioFormat(self.RATE, 1, 16))
            out.write(bytes(2048))
            self.assertEqual(2048, out.queued_size())

    def test_an_object_that_does_not_print_ibuf_keeps_the_plain_byte_clock(self):
        out = I2SPCMOutput(FakeI2S(), AudioFormat(16000, 1, 16))
        out.write(bytes(3200))
        self.assertEqual(3200, out.queued_size())

    def test_a_second_stream_after_drain_waits_one_buffer(self):
        out = self._output()
        out.write(bytes(self.RATE * 2))
        out.drain()
        self.clock.advance(500)
        out.write(bytes(self.RATE))
        queued_ms = out.queued_size() * 1000 // (self.RATE * 2)
        self.assertAlmostEqual(self._left_ms(), queued_ms, delta=15)


class AudioOutTests(unittest.TestCase):
    def setUp(self):
        from audiodev import sample_out

        # These fake samples exercise the interpreter's lookahead schedule.
        # A native pump installed on the test host cannot pull them.
        self.enterContext(mock.patch("audiodev.pump.available", return_value=False))
        self.sample_out = sample_out
        self.fake_audiocore = FakeAudiocore()
        self._orig_audiocore = sys.modules.get("audiocore")
        sys.modules["audiocore"] = self.fake_audiocore
        self.clock = _FakeClock()
        self._orig_ticks_ms = sample_out.ticks_ms
        self._orig_ticks_diff = sample_out.ticks_diff
        sample_out.ticks_ms = self.clock.ms
        sample_out.ticks_diff = self.clock.diff
        self.fmt = AudioFormat(8000, 1, 16)
        self.transport = FakePCMOutput(self.fmt)

    def tearDown(self):
        if self._orig_audiocore is None:
            sys.modules.pop("audiocore", None)
        else:
            sys.modules["audiocore"] = self._orig_audiocore
        self.sample_out.ticks_ms = self._orig_ticks_ms
        self.sample_out.ticks_diff = self._orig_ticks_diff

    def test_play_pulls_immediately(self):
        # chunk_ms=40, lookahead_chunks=2 @ 8kHz -> 640 frames = 1280 bytes
        # wanted on the very first play(); each fake chunk is 200 bytes, so
        # several are needed and the sample isn't drained by one call.
        chunks = [bytes(200) for _ in range(20)]
        sample = FakeSample(chunks)
        out = self.sample_out.AudioOut(self.transport, chunk_ms=40, lookahead_chunks=2)
        out.play(sample)
        self.assertEqual(self.fake_audiocore.reset_calls, 1)
        self.assertGreater(len(self.transport.data), 0)
        self.assertTrue(out.playing)

    def _drip_pace(self):
        class Drip(FakePCMOutput):
            allowance = 0

            def _write(self, buf):
                count = min(self.allowance, len(buf))
                self.allowance -= count
                self.data.extend(buf[:count])
                return count

        inner = Drip(self.fmt)
        return inner, pace_output(inner, queue_ms=80)

    def test_a_one_second_block_over_a_pace_output_is_sent_across_ticks(self):
        inner, pace = self._drip_pace()
        block = bytes(i % 251 for i in range(16000))  # one 1 s block at 8 kHz mono 16-bit
        out = self.sample_out.AudioOut(pace, chunk_ms=40, lookahead_chunks=2)
        out.play(FakeSample([block]))
        for _ in range(200):
            inner.allowance = 640
            self.clock.advance(40)
            out.service()
            if bytes(inner.data) == block:
                break
        self.assertEqual(0, pace.lost_bytes)
        self.assertEqual(block, bytes(inner.data))

    def test_a_burst_over_a_stuck_pace_output_waits_in_audioout_and_drops_nothing(self):
        class Closed(FakePCMOutput):
            def _write(self, buf):
                return 0

        pace = pace_output(Closed(self.fmt), queue_ms=10)
        out = self.sample_out.AudioOut(pace, chunk_ms=40, lookahead_chunks=2)
        with mock.patch("audiodev._pace_sleep_ms", side_effect=AssertionError("waited")):
            out.play(FakeSample([bytes(200) for _ in range(20)]))
        self.assertEqual(0, pace.lost_bytes)

    def test_constructor_retains_audiocore(self):
        out = self.sample_out.AudioOut(self.transport)
        self.assertIs(out._audiocore, self.fake_audiocore)

    def test_cpython_missing_package_error_has_exact_install_command(self):
        from audiodev import sample_out

        real_import = __import__

        def import_without_audiocore(name, *args, **kwargs):
            if name == "audiocore":
                raise ImportError("missing")
            return real_import(name, *args, **kwargs)

        with mock.patch("builtins.__import__", side_effect=import_without_audiocore):
            with self.assertRaisesRegex(
                ImportError,
                r"python -m pip install omnipython-audiodsp",
            ):
                sample_out.AudioOut(FakePCMOutput(AudioFormat(8000, 1, 16)))

    def test_micropython_missing_module_error_names_audiodsp_usermod(self):
        from audiodev import sample_out

        real_import = __import__

        def import_without_audiocore(name, *args, **kwargs):
            if name == "audiocore":
                raise ImportError("missing")
            return real_import(name, *args, **kwargs)

        with mock.patch("builtins.__import__", side_effect=import_without_audiocore), mock.patch.object(
            sys, "implementation", SimpleNamespace(name="micropython")
        ):
            with self.assertRaisesRegex(ImportError, "OmniPython firmware has"):
                sample_out.AudioOut(FakePCMOutput(AudioFormat(8000, 1, 16)))

    def test_stop_halts_playback(self):
        sample = FakeSample([bytes(200) for _ in range(50)])
        out = self.sample_out.AudioOut(self.transport, chunk_ms=40)
        out.play(sample)
        out.stop()
        self.assertFalse(out.playing)
        written_before = len(self.transport.data)
        self.clock.advance(1000)
        out.service()
        self.assertEqual(len(self.transport.data), written_before)

    def test_pause_resume(self):
        sample = FakeSample([bytes(200) for _ in range(50)])
        out = self.sample_out.AudioOut(self.transport, chunk_ms=40)
        out.play(sample)
        written_at_play = len(self.transport.data)
        out.pause()
        self.assertTrue(out.paused)
        self.clock.advance(1000)
        out.service()
        self.assertEqual(len(self.transport.data), written_at_play)  # no growth while paused
        out.resume()
        self.assertFalse(out.paused)
        self.clock.advance(200)
        out.service()
        self.assertGreater(len(self.transport.data), written_at_play)

    def test_loop_reaches_completion_and_resets(self):
        # A short sample fully drains inside the first play()'s lookahead
        # pull; looping means it keeps going rather than stopping.
        sample = FakeSample([bytes(64), bytes(64)])
        out = self.sample_out.AudioOut(self.transport, chunk_ms=40)
        out.play(sample, loop=True)
        self.assertGreater(self.fake_audiocore.reset_calls, 1)
        self.assertTrue(out.playing)

    def test_no_loop_stops_at_completion(self):
        sample = FakeSample([bytes(64), bytes(64)])
        out = self.sample_out.AudioOut(self.transport, chunk_ms=40)
        out.play(sample, loop=False)
        self.assertFalse(out.playing)

    def test_format_mismatch_raises(self):
        sample = FakeSample([bytes(64)], bits_per_sample=8, channel_count=2)
        out = self.sample_out.AudioOut(self.transport, chunk_ms=40)
        with self.assertRaises(ValueError):
            out.play(sample)

    def test_sample_rate_mismatch_does_not_raise(self):
        # No resampling: bits/channels must match, but a different
        # sample_rate on the source object (not consulted by AudioOut at
        # all) is not an error -- see sample_out.py's module docstring.
        sample = FakeSample([bytes(64)])  # bits/channels match self.fmt
        out = self.sample_out.AudioOut(self.transport, chunk_ms=40)
        out.play(sample)  # must not raise
        self.assertTrue(True)

    def test_volume_and_codec_forward_to_transport(self):
        out = self.sample_out.AudioOut(self.transport)
        out.set_volume(42)
        self.assertEqual(out.volume, 42)
        self.assertEqual(out.volume, self.transport.volume)
        out.mute(True)
        self.assertTrue(out.muted)

    def test_close_stops_and_closes_transport(self):
        sample = FakeSample([bytes(200) for _ in range(50)])
        out = self.sample_out.AudioOut(self.transport, chunk_ms=40)
        out.play(sample)
        out.close()
        self.assertFalse(out.playing)
        self.assertEqual(self.transport.close_count, 1)

    def test_typed_memoryview_chunks_do_not_double_production(self):
        # The real audiodsp usermod's get_buffer() once returned typed ('h')
        # memoryviews whose len() is the SAMPLE count, not bytes; trusting
        # len(buf) made the pump under-count 16-bit PCM by 2x and produce at
        # twice realtime, saturating the transport (500ms blocking writes,
        # stall recycles -- the desktop "intermittent/laggy piano"). The pump
        # now calibrates bytes-per-len-unit from the first chunk; a synth-like
        # endless source in each unit must pace at ~realtime either way.
        raw = bytes(range(254))  # 127 whole frames, an odd number of samples
        for kind in ("typed", "bytes"):

            class EndlessSample:
                bits_per_sample = 16
                channel_count = 1

                def reset(self_inner):
                    pass

                def next_chunk(self_inner):
                    if kind == "typed":
                        return memoryview(raw).cast("h")
                    return raw

            sample = EndlessSample()
            sample._pos = 0
            sample._chunks = [None, None]  # keep FakeAudiocore reporting MORE_DATA
            with self.subTest(kind=kind):
                transport = FakePCMOutput(self.fmt, partial=65)
                out = self.sample_out.AudioOut(transport, chunk_ms=40, lookahead_chunks=2)
                out.play(sample)
                for _ in range(25):
                    self.clock.advance(40)
                    out.service()
                # 1000ms elapsed + 80ms lookahead at 8kHz mono 16-bit
                expected = (1000 + 80) * 16
                written = len(transport.data)
                self.assertEqual(transport.data, raw * (written // len(raw)))
                self.assertEqual(out._played_frames, written // self.fmt.frame_size)
                self.assertLess(abs(written - expected), 600,
                                "pump wrote %d bytes, expected ~%d" % (written, expected))

    def test_backpressure_skips_pull_and_drains_backlog(self):
        # A transport backlog (priming, stall catch-up) must drain back to
        # the lookahead level instead of riding ahead of every note forever:
        # when queued_size() exceeds lookahead+1 chunks, the pump skips the
        # pull (marking the schedule consumed, so resuming is per-tick, not
        # a catch-up burst that would re-flood the queue).
        class BackloggedTransport(FakePCMOutput):
            def __init__(self, fmt):
                super().__init__(fmt)
                self.backlog = 0

            def queued_size(self):
                return self.backlog

        transport = BackloggedTransport(self.fmt)
        sample = FakeSample([bytes(200) for _ in range(200)])
        out = self.sample_out.AudioOut(transport, chunk_ms=40, lookahead_chunks=2)
        out.play(sample)
        written_at_play = len(transport.data)

        # cap = (2+1) chunks * 40ms * 16 B/ms = 5760 bytes; report more
        transport.backlog = 8000
        for _ in range(5):
            self.clock.advance(40)
            out.service()
        self.assertEqual(len(transport.data), written_at_play,
                         "pump pulled against a saturated transport")
        self.assertTrue(out.playing)

        # backlog cleared: per-tick pulls resume, without a catch-up burst
        transport.backlog = 0
        self.clock.advance(40)
        out.service()
        resumed = len(transport.data) - written_at_play
        self.assertGreater(resumed, 0)
        self.assertLessEqual(resumed, 3 * 40 * 16,
                             "resume pulled a catch-up burst, not per-tick chunks")

    def test_backpressure_cap_clears_the_priming_threshold(self):
        # A transport with a prebuffer above the lookahead cap must still be
        # fed: a freshly primed device stays paused (consuming nothing) until
        # _prebuffer_bytes are queued, so a cap below that deadlocks in
        # silence -- pump waiting on drain, device waiting on bytes.
        class PrimingTransport(FakePCMOutput):
            _prebuffer_bytes = 4000  # > (2+1) chunks * 40ms * 16B/ms = 1920

            def queued_size(self):
                # everything written and nothing consumed: still priming
                return len(self.data)

        transport = PrimingTransport(self.fmt)
        sample = FakeSample([bytes(200) for _ in range(200)])
        out = self.sample_out.AudioOut(transport, chunk_ms=40, lookahead_chunks=2)
        out.play(sample)
        for _ in range(10):
            self.clock.advance(40)
            out.service()
        self.assertGreater(
            len(transport.data), transport._prebuffer_bytes,
            "pump stopped feeding a still-priming transport (deadlock)")

    def test_a_wrapper_that_forwards_the_interface_does_not_deadlock(self):
        # omnipython#54. Put anything between AudioOut and a queued transport
        # -- a tee, a logger, a volume shim -- and the audio used to stop
        # after about a tenth of a second, with no exception and no message,
        # because the backpressure cap read the priming threshold off a
        # PRIVATE attribute the wrapper had no reason to know about.
        #
        # `prebuffer_bytes` is part of the interface now, so a wrapper that
        # forwards what it is documented to forward gets this right without
        # knowing why it matters.
        class PrimingTransport(FakePCMOutput):
            _prebuffer_bytes = 4000

            def queued_size(self):
                return len(self.data)      # priming: nothing consumed yet

        class Wrapper:
            """Forwards the documented PCMOutput interface and nothing else."""

            def __init__(self, inner):
                self.inner = inner

            format = property(lambda self: self.inner.format)
            codec = property(lambda self: self.inner.codec)
            volume = property(lambda self: self.inner.volume)
            muted = property(lambda self: self.inner.muted)
            prebuffer_bytes = property(lambda self: self.inner.prebuffer_bytes)

            def set_volume(self, percent):
                return self.inner.set_volume(percent)

            def mute(self, value=True):
                return self.inner.mute(value)

            def open(self):
                return self.inner.open()

            def close(self):
                return self.inner.close()

            def service(self):
                return self.inner.service()

            def queued_size(self):
                return self.inner.queued_size()

            def write(self, buf):
                return self.inner.write(buf)

        inner = PrimingTransport(self.fmt)
        out = self.sample_out.AudioOut(Wrapper(inner), chunk_ms=40,
                                       lookahead_chunks=2)
        out.play(FakeSample([bytes(200) for _ in range(200)]))
        for _ in range(10):
            self.clock.advance(40)
            out.service()
        self.assertGreater(
            len(inner.data), inner._prebuffer_bytes,
            "a wrapper forwarding the whole interface still deadlocked")
        self.assertEqual(0, out.stalls,
                         "it should not have needed the stall guard")

    def test_a_transport_that_stops_consuming_is_pushed_past_the_cap(self):
        # The other half of omnipython#54, and the more valuable one: a cap is
        # a latency guard, not a fact about the device. A wrapper that cannot
        # say what it needs to prime -- every wrapper written before
        # `prebuffer_bytes` existed -- still caps below the threshold and
        # still wedges. So the skip is only believed while the queue is
        # MOVING, and a queue that has not fallen for `_stall_ticks` skips
        # gets fed anyway. That also catches a sink that has died for reasons
        # nobody wrote a guard for, which is the same observable signature.
        class PrimingTransport(FakePCMOutput):
            _prebuffer_bytes = 4000

            def queued_size(self):
                return len(self.data)

        class Deaf:
            """A wrapper that hides the threshold: the old, naive shape."""

            def __init__(self, inner):
                self.inner = inner

            format = property(lambda self: self.inner.format)
            codec = property(lambda self: self.inner.codec)
            volume = property(lambda self: self.inner.volume)
            muted = property(lambda self: self.inner.muted)

            def set_volume(self, percent):
                return self.inner.set_volume(percent)

            def mute(self, value=True):
                return self.inner.mute(value)

            def open(self):
                return self.inner.open()

            def close(self):
                return self.inner.close()

            def service(self):
                return self.inner.service()

            def queued_size(self):
                return self.inner.queued_size()

            def write(self, buf):
                return self.inner.write(buf)

        inner = PrimingTransport(self.fmt)
        out = self.sample_out.AudioOut(Deaf(inner), chunk_ms=40,
                                       lookahead_chunks=2)
        out.play(FakeSample([bytes(200) for _ in range(200)]))
        wedged = len(inner.data)
        for _ in range(30):
            self.clock.advance(40)
            out.service()
        self.assertGreater(out.stalls, 0,
                           "the pump never noticed the queue had stopped")
        self.assertGreater(
            len(inner.data), wedged,
            "a transport that stopped consuming was never fed again")
        self.assertGreater(
            len(inner.data), inner._prebuffer_bytes,
            "the stall guard did not push it past its priming threshold")

    def test_the_stall_guard_leaves_a_draining_queue_alone(self):
        # The control. A suite of only failures proves a guard always fires:
        # a transport whose queue actually falls must never be pushed past
        # the cap, however long it stays above it.
        class Draining(FakePCMOutput):
            def __init__(self, fmt):
                super().__init__(fmt)
                self.backlog = 20000

            def queued_size(self):
                return self.backlog

            def service(self):
                self.backlog -= 200      # a real device consumes

        transport = Draining(self.fmt)
        out = self.sample_out.AudioOut(transport, chunk_ms=40,
                                       lookahead_chunks=2)
        out.play(FakeSample([bytes(200) for _ in range(200)]))
        written = len(transport.data)
        for _ in range(30):
            self.clock.advance(40)
            out.service()
        self.assertEqual(0, out.stalls,
                         "a draining queue was mistaken for a stalled one")
        self.assertEqual(written, len(transport.data),
                         "the pump pulled against a draining backlog")

    def test_a_stall_keeps_a_lookahead_above_the_catchup_limit(self):
        # omnipython#394: the catch-up limit counts from the lookahead, so a
        # lookahead larger than `max_catchup_chunks` survives a stall. The
        # device here plays its queue in real time, so what it holds after
        # each tick is the latency the pump really keeps.
        rate = 8000
        fmt = AudioFormat(rate, 1, 16)
        clock = self.clock

        class Device(FakePCMOutput):
            def queued_size(self):
                consumed = clock.now * rate // 1000 * 2
                return max(0, len(self.data) - consumed)

        device = Device(fmt)
        out = self.sample_out.AudioOut(device, chunk_ms=10, lookahead_chunks=12,
                                       max_catchup_chunks=5)
        out.play(FakeSample([bytes(160) for _ in range(2000)]))
        chunk = 80 * 2
        self.assertGreaterEqual(device.queued_size(), 12 * chunk,
                                "the first pull stopped short of the lookahead")
        # A tick every 10 ms, then one 70 ms stall, then ticks again.
        for gap in [10] * 20 + [70] + [10] * 20:
            clock.advance(gap)
            out.service()
        self.assertGreaterEqual(device.queued_size(), 12 * chunk,
                                "a stall cut the lookahead back to the catch-up limit")

    def test_channel_adapter_forwards_the_priming_threshold(self):
        # `ChannelAdapter` is not hypothetical: this repository ships it and
        # calls it "the producer-facing PCMOutput". It is what a mono graph
        # on a stereo device gets, and before omnipython#54 it answered 0.
        stereo = AudioFormat(rate=48000, channels=2, bits=16)
        mono = AudioFormat(rate=48000, channels=1, bits=16)

        class PrimingTransport(FakePCMOutput):
            _prebuffer_bytes = 4000

        inner = PrimingTransport(stereo)
        adapter = audiodev.adapt_channels(inner, mono)
        self.assertIsNot(adapter, inner, "no wrapper was built at all")
        # Counted in the wrapper's own frames, like queued_size: a mono
        # writer needs half the bytes to fill the same wire.
        self.assertEqual(2000, adapter.prebuffer_bytes)

    def test_attach_callback_tolerates_timer_arg(self):
        # appdev.App._dispatch_tick always calls a subscribed callback with
        # one positional arg (the timer object) -- attach() must adapt
        # service() (a plain zero-arg method, like every sibling
        # PCMOutput.service()) to that convention, not assume the app never
        # passes one.
        sample = FakeSample([bytes(200) for _ in range(50)])
        out = self.sample_out.AudioOut(self.transport, chunk_ms=40)
        out.play(sample)
        app = FakeApp()
        out.attach(app)
        app.fire(object())  # simulates _dispatch_tick(timer_obj)


class FakeApp:
    """Minimal app.every()-shaped double, matching appdev.App's contract."""

    def __init__(self):
        self._callback = None

    def every(self, _ms, callback):
        self._callback = callback
        return _FakeTimerSubscription()

    def fire(self, timer_obj):
        self._callback(timer_obj)


class _FakeTimerSubscription:
    def cancel(self):
        pass


class ToneTests(unittest.TestCase):
    def test_tone_and_async_stop(self):
        async def run():
            stream = FakeTone()
            power = []
            tone = PWMToneOutput(stream, power=power.append)
            self.assertIsInstance(tone, ToneOutput)
            tone.set_volume(25)
            tone.play(440)
            self.assertEqual((stream.frequency, stream.level), (440, 25))
            await tone.aplay(880, 1)
            self.assertTrue(stream.stopped)
            tone.close()
            self.assertEqual(power, [True, False])

        asyncio.run(run())


class AudioFactoryTests(unittest.TestCase):
    def test_carries_capability_and_forwards_call(self):
        seen = {}

        def ctor(format=None, **kwargs):
            seen["format"] = format
            seen["kwargs"] = kwargs
            return "device"

        cap = AudioCapability(AudioFormat(24000, 1, 16), channels=(1, 2))
        factory = AudioFactory(ctor, cap)
        self.assertIs(cap, factory.capability)
        fmt = AudioFormat(44100, 2, 16)
        self.assertEqual("device", factory(fmt, latency="low"))
        self.assertIs(fmt, seen["format"])
        self.assertEqual({"latency": "low"}, seen["kwargs"])

    def test_capability_is_the_only_discovery_surface(self):
        """No ``max_channels`` beside ``capability``. Two ways to ask one
        question is the quirk this contract is removing."""
        cap = AudioCapability(AudioFormat(24000, 1, 16), channels=(1, 2))
        factory = AudioFactory(lambda format=None, **kw: None, cap)
        self.assertFalse(hasattr(factory, "max_channels"))

    def test_rejects_a_non_capability(self):
        with self.assertRaises(TypeError):
            AudioFactory(lambda format=None: None, 2)


class ChannelAdapterTests(unittest.TestCase):
    def test_identity_when_channels_match(self):
        fmt = AudioFormat(44100, 1, 16)
        pcm = FakePCMOutput(fmt)
        self.assertIs(pcm, adapt_channels(pcm, fmt))

    def test_stereo_write_averages_to_mono(self):
        inner = FakePCMOutput(AudioFormat(44100, 1, 16))
        pcm = adapt_channels(inner, AudioFormat(44100, 2, 16))
        pcm.open()
        pcm.write(bytes((100, 0, 50, 0)))  # 100, 50 little-endian s16
        self.assertEqual(bytes((75, 0)), bytes(inner.data))

    def test_queued_size_is_in_source_bytes(self):
        inner = FakePCMOutput(AudioFormat(44100, 1, 16))
        pcm = adapt_channels(inner, AudioFormat(44100, 2, 16))
        inner.queued_size = lambda: 100
        self.assertEqual(200, pcm.queued_size())

    def test_try_write_reports_source_bytes(self):
        inner = FakePCMOutput(AudioFormat(44100, 1, 16), partial=2)
        pcm = adapt_channels(inner, AudioFormat(44100, 2, 16))
        pcm.open()
        # 4 source bytes remix to 2 dest; inner takes both dest bytes.
        self.assertEqual(4, pcm.try_write(bytes((100, 0, 50, 0))))
        self.assertEqual(2, len(inner.data))


class InputChannelAdapterTests(unittest.TestCase):
    @staticmethod
    def s16(*values):
        return b"".join(int(v).to_bytes(2, "little", signed=True) for v in values)

    def test_identity_when_channels_match(self):
        fmt = AudioFormat(16000, 2, 16)
        pcm = FakePCMInput(fmt, b"")
        self.assertIs(pcm, adapt_input_channels(pcm, fmt))

    def test_stereo_capture_averages_to_mono(self):
        inner = FakePCMInput(AudioFormat(16000, 2, 16), self.s16(100, 50, -3, 0))
        pcm = adapt_input_channels(inner, AudioFormat(16000, 1, 16))
        buf = bytearray(4)
        self.assertEqual(4, pcm.readinto(buf))
        # -3 and 0 truncate toward zero, as the C remix does.
        self.assertEqual(self.s16(75, -1), bytes(buf))
        self.assertTrue(inner.is_open)

    def test_mono_capture_copies_to_stereo(self):
        inner = FakePCMInput(AudioFormat(16000, 1, 16), self.s16(7, -8))
        pcm = adapt_input_channels(inner, AudioFormat(16000, 2, 16))
        buf = bytearray(8)
        self.assertEqual(8, pcm.readinto(buf))
        self.assertEqual(self.s16(7, 7, -8, -8), bytes(buf))

    def test_short_read_counts_whole_frames(self):
        inner = FakePCMInput(AudioFormat(16000, 2, 16), self.s16(10, 20))
        pcm = adapt_input_channels(inner, AudioFormat(16000, 1, 16))
        buf = bytearray(8)
        self.assertEqual(2, pcm.readinto(buf))
        self.assertEqual(self.s16(15), bytes(buf[:2]))

    def test_gain_and_mute_are_the_inner_devices(self):
        inner = FakePCMInput(AudioFormat(16000, 2, 16), self.s16(1000, 1000))
        pcm = adapt_input_channels(inner, AudioFormat(16000, 1, 16))
        pcm.set_gain(50)
        self.assertEqual(50, inner.gain)
        buf = bytearray(2)
        pcm.readinto(buf)
        self.assertEqual(self.s16(500), bytes(buf))  # scaled once, by the inner device
        pcm.mute()
        self.assertTrue(inner.muted)

    def test_async_capture(self):
        async def run():
            inner = FakePCMInput(AudioFormat(16000, 2, 16), self.s16(4, 2))
            pcm = adapt_input_channels(inner, AudioFormat(16000, 1, 16))
            buf = bytearray(2)
            self.assertEqual(2, await pcm.areadinto(buf))
            self.assertEqual(self.s16(3), bytes(buf))

        asyncio.run(run())

    def test_refuses_another_rate(self):
        inner = FakePCMInput(AudioFormat(16000, 2, 16), b"")
        with self.assertRaises(ValueError):
            adapt_input_channels(inner, AudioFormat(48000, 1, 16))


class NegotiateTests(unittest.TestCase):
    """The board declares facts; negotiate() holds the policy.

    Boards used to hand-write ``_require_format()`` each, which meant each
    reimplemented validation with its own error text -- and the P4's copy
    contradicted itself (``_MAX_CHANNELS = 1`` beside an ``audio_out`` that
    accepted 2, while ``audio_in`` raised on the same request).
    """

    P4 = None

    def setUp(self):
        # The Waveshare P4: mono speaker, but the wire takes two slots.
        self.P4 = AudioCapability(
            AudioFormat(24000, 1, 16), channels=(1, 2), native_channels=1
        )

    def test_default_when_nothing_requested(self):
        wire, source = negotiate(self.P4)
        self.assertEqual(AudioFormat(24000, 1, 16), wire)
        self.assertIs(wire, source)

    def test_stereo_on_a_mono_speaker_needs_no_remix(self):
        """The heart of the channels/native_channels split.

        The P4's speaker is mono, but ES8311 clocks two slots and feeds one
        speaker -- so Connect's 44.1k stereo opens I2S.STEREO and nothing is
        mixed down. A capability that could not say this would force the
        board to either refuse stereo or mix it needlessly.
        """
        asked = AudioFormat(44100, 2, 16)
        wire, source = negotiate(self.P4, asked)
        self.assertIs(wire, source)
        self.assertEqual(2, wire.channels)
        self.assertEqual(1, self.P4.native_channels)

    def test_a_truly_mono_wire_bridges_to_stereo_content(self):
        cap = AudioCapability(AudioFormat(16000, 1, 16))  # channels=(1,)
        wire, source = negotiate(cap, AudioFormat(16000, 2, 16))
        self.assertIsNot(wire, source)
        self.assertEqual(1, wire.channels)
        self.assertEqual(2, source.channels)

    def test_mono_content_expands_onto_a_stereo_only_wire(self):
        cap = AudioCapability(AudioFormat(16000, 2, 16))  # channels=(2,)
        wire, source = negotiate(cap, AudioFormat(16000, 1, 16))
        self.assertEqual(2, wire.channels)
        self.assertEqual(1, source.channels)

    def test_a_rate_the_board_cannot_clock_raises(self):
        cap = AudioCapability(AudioFormat(16000, 2, 16), rates=(16000, 48000))
        with self.assertRaisesRegex(ValueError, "does not.*resample"):
            negotiate(cap, AudioFormat(44100, 2, 16))

    def test_continuous_rates_accept_anything(self):
        wire, _ = negotiate(self.P4, AudioFormat(48000, 1, 16))
        self.assertEqual(48000, wire.rate)

    def test_width_mismatches_raise_rather_than_substitute(self):
        for bad in (
            AudioFormat(24000, 1, 32),
            AudioFormat(24000, 1, 16, signed=False),
            AudioFormat(24000, 1, 16, byteorder="big"),
        ):
            with self.assertRaises(ValueError):
                negotiate(self.P4, bad)

    def test_three_channels_is_refused_not_truncated(self):
        with self.assertRaises(ValueError):
            negotiate(self.P4, AudioFormat(24000, 3, 16))

    def test_tone_roles_take_no_format(self):
        cap = AudioCapability(None, kind="tone")
        self.assertEqual((None, None), negotiate(cap))
        with self.assertRaisesRegex(ValueError, "not PCM"):
            negotiate(cap, AudioFormat(24000, 1, 16))

    def test_a_board_that_cannot_open_its_own_default_fails_at_import(self):
        """Planted fault: a capability whose default is outside its own
        declared limits. Without this check the board imports fine and
        ``audio_out()`` with no argument explodes on the hardware."""
        with self.assertRaises(ValueError):
            AudioCapability(AudioFormat(44100, 1, 16), rates=(16000,))


class RemixInjectionTests(unittest.TestCase):
    """audiodev must not import audiodsp. The fast path is handed in."""

    def test_default_remix_is_the_pure_python_one(self):
        inner = FakePCMOutput(AudioFormat(44100, 1, 16))
        pcm = adapt_channels(inner, AudioFormat(44100, 2, 16))
        self.assertIs(audiodev._remix_s16_py, pcm.remix)

    def test_injected_remix_is_used(self):
        calls = []

        def spy(src, src_ch, dst_ch, dest=None):
            calls.append((src_ch, dst_ch))
            return audiodev._remix_s16_py(src, src_ch, dst_ch, dest)

        inner = FakePCMOutput(AudioFormat(44100, 1, 16))
        pcm = adapt_channels(inner, AudioFormat(44100, 2, 16), remix=spy)
        pcm.open()
        pcm.write(bytes((100, 0, 50, 0)))
        self.assertEqual([(2, 1)], calls)
        self.assertEqual(bytes((75, 0)), bytes(inner.data))

    def test_audiodev_core_imports_no_audiodsp(self):
        """The layering rule, asserted rather than trusted.

        PR #31 added ``from audiomath import remix_s16`` to this module and
        nothing caught it. audiodev/__init__.py and every transport backend
        must be importable with no DSP package present -- that is what lets
        a headless Connect speaker or USB audio pump run on firmware without
        one. Only sample_out.py and accel.py may reach for audiodsp.
        """
        import ast
        import pathlib

        audiodsp_names = {
            "audiocore", "audioutility", "audiomixer", "audiofilters",
            "synthio", "_audiodsp", "audioeffects", "audioinstruments",
            # The pump's platform driver. Not a DSP package, but the same
            # rule for the same reason: stock firmware does not have it.
            "_audioif",
        }
        allowed = {"sample_out.py", "accel.py"}
        root = pathlib.Path(__file__).resolve().parent.parent / "lib" / "audiodev"
        # `tree.body`, not `ast.walk`: what breaks importability is an import
        # at MODULE level. pump.py reaches for `_audioif` inside `driver()`,
        # for `audiocore` in a constructor that has already refused a
        # firmware with no `audiopump.Ring`, and for `audiomixer` in a method
        # only a running pump calls -- none of which runs on a board with no
        # DSP package, which is why the blockade below imports it clean. A
        # walk counted all three and made the rule unstatable rather than
        # strict. The rule's own words are "must be importable"; that is what
        # is asserted now, twice.
        offenders = []
        for path in sorted(root.glob("*.py")):
            if path.name in allowed:
                continue
            tree = ast.parse(path.read_text())
            for node in tree.body:
                if isinstance(node, ast.Import):
                    names = [a.name.split(".")[0] for a in node.names]
                elif isinstance(node, ast.ImportFrom):
                    names = [(node.module or "").split(".")[0]]
                else:
                    continue
                for name in names:
                    if name in audiodsp_names:
                        offenders.append("%s: %s" % (path.name, name))
        self.assertEqual([], offenders)

        # And the property itself, not a reading of the source: import every
        # module with all eight DSP names unimportable. A deferred import is
        # a free pass only if it is genuinely never reached at import time,
        # and this is what says so -- it catches what a walk of the source
        # cannot, a deferred import on a path that runs anyway.
        #
        # In a subprocess, because the blockade means deleting and
        # re-importing every `audiodev` module, and doing that in this
        # interpreter left I2SAdapterTests bound to a different copy of
        # audiodev.i2s_audio than the one it patches. A test that breaks its
        # neighbours is worse than the rule it enforces.
        #
        # An ImportError for anything else -- _sdl2, uwin32, _wasm_bridge --
        # is a missing desktop backend, not a layering breach, so only the
        # eight count.
        import subprocess
        import sys

        prove = """
import importlib, pathlib, sys
DSP = %r
root = pathlib.Path(%r)
allowed = %r


class Blockade:
    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] in DSP:
            raise ImportError("no DSP package on this board: %%s" %% name)
        return None


sys.path.insert(0, str(root.parent))
sys.meta_path.insert(0, Blockade())
bad = []
names = ["audiodev"] + ["audiodev." + p.stem for p in sorted(root.glob("*.py"))
                        if p.name not in allowed and p.name != "__init__.py"]
for name in names:
    for loaded in [k for k in sys.modules
                   if k == "audiodev" or k.startswith("audiodev.")]:
        del sys.modules[loaded]
    try:
        importlib.import_module(name)
    except ImportError as failure:
        if any(dsp in str(failure) for dsp in DSP):
            bad.append("%%s: %%s" %% (name, failure))
    except Exception as failure:
        bad.append("%%s: %%s: %%s" %% (name, type(failure).__name__, failure))
for line in bad:
    print(line)
""" % (sorted(audiodsp_names), str(root), sorted(allowed))
        proof = subprocess.run([sys.executable, "-c", prove],
                               capture_output=True, text=True)
        self.assertEqual(0, proof.returncode, proof.stderr)
        self.assertEqual([], proof.stdout.splitlines())


class RemixRoundingTests(unittest.TestCase):
    """The averaging edge, which a weak test waves straight through.

    While benchmarking a faster remix on an ESP32 I checked it against
    ``avg(100, 50) == 75`` and ``avg(-100, -50) == -75`` and called it
    correct. Both pairs sum to EVEN numbers, so neither exercises the
    rounding rule at all -- the candidate was flooring where the C
    implementation truncates toward zero, and it disagreed on every odd
    negative sum. An exhaustive sweep found it immediately.
    """

    @staticmethod
    def _reference(a, b):
        """What audiodsp_remix_s16 does: average, truncating toward zero."""
        total = a + b
        return total // 2 if total >= 0 else -((-total) // 2)

    def test_stereo_to_mono_truncates_toward_zero_exhaustively(self):
        for a in range(-8, 9):
            for b in range(-8, 9):
                got = struct.unpack(
                    "<h", audiodev._remix_s16_py(struct.pack("<hh", a, b), 2, 1)
                )[0]
                self.assertEqual(
                    self._reference(a, b), got, "avg(%d, %d)" % (a, b)
                )

    def test_odd_negative_sums_are_where_flooring_differs(self):
        """Names the exact discrepancy, so a future rewrite cannot lose it."""
        # -3 + -2 = -5. Truncating gives -2; flooring gives -3.
        got = struct.unpack(
            "<h", audiodev._remix_s16_py(struct.pack("<hh", -3, -2), 2, 1)
        )[0]
        self.assertEqual(-2, got)
        self.assertNotEqual(-5 >> 1, got)

    def test_full_scale_negatives_do_not_wrap(self):
        got = struct.unpack(
            "<h", audiodev._remix_s16_py(struct.pack("<hh", -32768, -32767), 2, 1)
        )[0]
        self.assertEqual(-32767, got)

    def test_expansion_may_alias_its_source(self):
        """Documented property: the 1->2 pass runs backwards for this."""
        buf = bytearray(struct.pack("<hh", 111, 222) + bytes(4))
        audiodev._remix_s16_py(memoryview(buf)[:4], 1, 2, buf)
        self.assertEqual((111, 111, 222, 222), struct.unpack("<hhhh", buf))

    def test_dest_too_small_raises_rather_than_truncating(self):
        with self.assertRaisesRegex(ValueError, "dest is too small"):
            audiodev._remix_s16_py(bytes(800), 2, 1, bytearray(200))

    def test_odd_sized_source_raises(self):
        with self.assertRaisesRegex(ValueError, "whole number of frames"):
            audiodev._remix_s16_py(bytes(6), 2, 1)


class PaceOutputTests(unittest.TestCase):
    def test_stashes_when_inner_write_takes_nothing(self):
        class Closed(FakePCMOutput):
            def _write(self, buf):
                return 0

        inner = Closed(AudioFormat(44100, 2, 16))
        pcm = pace_output(inner, queue_ms=10)
        pcm.open()
        pcm.write(bytes(8))
        self.assertEqual(0, len(inner.data))
        self.assertEqual(8, pcm.queued_size())

    def test_flush_stops_when_inner_is_full(self):
        class Tracking(FakePCMOutput):
            def __init__(self, fmt, dma_bytes):
                super().__init__(fmt)
                self.writes = []
                self._queued = 0
                self._dma = dma_bytes

            def queued_size(self):
                return self._queued

            def _write(self, buf):
                room = self._dma - self._queued
                if room <= 0:
                    return 0
                take = len(buf) if len(buf) < room else room
                take -= take % self.format.frame_size
                if take <= 0:
                    return 0
                self.writes.append(take)
                self._queued += take
                self.data.extend(buf[:take])
                return take

        inner = Tracking(AudioFormat(44100, 2, 16), 1764)
        pcm = pace_output(inner, queue_ms=10)
        pcm.open()
        pcm._offer(bytes(4000))
        self.assertEqual([1764], inner.writes)
        self.assertEqual(1764, len(inner.data))
        # cap is 10 ms = 1764; leftover above that is dropped so write()
        # cannot grow a Python stash while waiting for I2S.
        self.assertEqual(1764 + 1764, pcm.queued_size())
        self.assertLessEqual(pcm._held, pcm._cap)

    def test_flush_keeps_remainder_when_inner_takes_nothing_more(self):
        class Gate(FakePCMOutput):
            def _write(self, buf):
                if len(self.data) >= 8:
                    return 0
                return super()._write(buf)

        inner = Gate(AudioFormat(44100, 2, 16), partial=8)
        pcm = pace_output(inner, queue_ms=80)
        pcm.open()
        # write() used to call inner.write(), which loops until every byte
        # lands or raises OSError on a 0-byte _write. DMA-full I2S is the
        # latter, and that was an audible skip once asyncio mode started
        # returning partial/zero instead of blocking.
        pcm.write(bytes(32))
        self.assertEqual(8, len(inner.data))
        self.assertEqual(24, pcm.queued_size())
        pcm.service()
        self.assertEqual(8, len(inner.data))
        self.assertEqual(24, pcm.queued_size())

    def test_queued_size_flushes_the_stash_into_a_drained_device(self):
        class Ring(FakePCMOutput):
            def __init__(self, fmt, dma_bytes):
                super().__init__(fmt)
                self._queued = 0
                self._dma = dma_bytes

            def queued_size(self):
                return self._queued

            def _write(self, buf):
                take = min(len(buf), self._dma - self._queued)
                take -= take % self.format.frame_size
                if take <= 0:
                    return 0
                self._queued += take
                self.data.extend(buf[:take])
                return take

        inner = Ring(AudioFormat(44100, 2, 16), 1764)
        pcm = pace_output(inner, queue_ms=10)
        pcm.open()
        pcm.write(bytes(3528))
        self.assertEqual(1764, pcm._held)
        # The DAC plays out its ring. A caller that writes only while
        # queued_size() is under 1764 must see the stash move into the
        # ring, or it never writes again and the DAC stays empty.
        inner._queued = 0
        self.assertEqual(1764, pcm.queued_size())
        self.assertEqual(0, pcm._held)
        self.assertEqual(3528, len(inner.data))

    def test_offer_returns_without_waiting_for_inner_drain(self):
        import audiodev as module

        class Drain(FakePCMOutput):
            def __init__(self, fmt, dma_bytes):
                super().__init__(fmt)
                self._queued = 0
                self._dma = dma_bytes

            def queued_size(self):
                return self._queued

            def _write(self, buf):
                room = self._dma - self._queued
                if room <= 0:
                    return 0
                take = len(buf) if len(buf) < room else room
                take -= take % self.format.frame_size
                if take <= 0:
                    return 0
                self._queued += take
                self.data.extend(buf[:take])
                return take

        inner = Drain(AudioFormat(44100, 2, 16), 1764)
        pcm = pace_output(inner, queue_ms=10)
        pcm.open()
        sleeps = []

        def fake_sleep(ms):
            sleeps.append(ms)

        old = module._pace_sleep_ms
        module._pace_sleep_ms = fake_sleep
        try:
            pcm._offer(bytes(4000))
            self.assertEqual([], sleeps)
            self.assertLessEqual(pcm._held, pcm._cap)
        finally:
            module._pace_sleep_ms = old

    def test_write_returns_when_the_device_frees_room_a_few_samples_at_a_time(self):
        # A 16 KB ring draining at 44.1 kHz stereo, where each write costs
        # 0.5 ms of DAC time: by the next call, 0.5 ms more has played, so a
        # full ring always takes a few bytes. Before the fix, _flush chased
        # that trickle until the stash was empty, so every write() waited out
        # the queue in real time and space() never fell (omnipython#464).
        class TrickleRing(FakePCMOutput):
            COST_BYTES = 88  # 0.5 ms at 176400 B/s, whole frames

            def __init__(self, fmt):
                super().__init__(fmt)
                self.queued = 0
                self.calls = 0

            def _write(self, buf):
                self.calls += 1
                self.queued = max(0, self.queued - self.COST_BYTES)
                take = min(len(buf), 16384 - self.queued)
                take -= take % self.format.frame_size
                self.queued += take
                self.data.extend(buf[:take])
                return take

        inner = TrickleRing(AudioFormat(44100, 2, 16))
        pcm = pace_output(inner)
        pcm.open()
        chunk = bytes(2048)
        spaces = []
        # Write the way a player loop does: only while space() has room for
        # another chunk. space() has to fall for the loop to get a turn.
        for _ in range(24):
            if pcm.space() < len(chunk):
                break
            before = inner.calls
            pcm.write(chunk)
            # Each call is 0.5 ms of DAC time, so a write that waits out the
            # stash makes dozens of them; one that returns makes a handful.
            self.assertLessEqual(inner.calls - before, 4)
            spaces.append(pcm.space())
        else:
            self.fail("space() never fell below a chunk: %r" % spaces)
        self.assertEqual(sorted(spaces, reverse=True), spaces)
        self.assertEqual(0, pcm.lost_bytes)

    def test_space_is_zero_when_stash_is_at_cap(self):
        class Closed(FakePCMOutput):
            def _write(self, buf):
                return 0

        inner = Closed(AudioFormat(44100, 2, 16))
        pcm = pace_output(inner, queue_ms=10)
        pcm.open()
        pcm._offer(bytes(4000))
        self.assertEqual(0, pcm.space())
        self.assertEqual(pcm._cap, pcm._held)

    def test_offer_takes_only_what_fits_and_drops_nothing(self):
        class Closed(FakePCMOutput):
            def _write(self, buf):
                return 0

        inner = Closed(AudioFormat(44100, 2, 16))
        pcm = pace_output(inner, queue_ms=10)
        pcm.open()
        self.assertEqual(pcm._cap, pcm._offer(bytes(4000)))
        self.assertEqual(0, pcm._offer(bytes(400)))
        self.assertEqual(pcm._cap, pcm._held)
        self.assertEqual(0, pcm.lost_bytes)

    def test_write_waits_for_the_ring_instead_of_dropping(self):
        import audiodev

        class Slow(FakePCMOutput):
            def __init__(self, fmt):
                super().__init__(fmt)
                self.busy = 5

            def _write(self, buf):
                if self.busy:
                    self.busy -= 1
                    return 0
                return super()._write(buf)

        inner = Slow(AudioFormat(44100, 2, 16))
        pcm = pace_output(inner, queue_ms=10)
        pcm.open()
        sleeps = []
        with mock.patch.object(audiodev, "_pace_sleep_ms", sleeps.append):
            self.assertEqual(4000, pcm.write(bytes(4000)))
        self.assertEqual(0, pcm.lost_bytes)
        self.assertEqual(4000, len(inner.data) + pcm._held)
        self.assertTrue(sleeps and set(sleeps) == {2})

    def test_write_of_a_partial_frame_raises_at_once(self):
        import audiodev

        pcm = pace_output(FakePCMOutput(AudioFormat(44100, 2, 16)), queue_ms=10)
        pcm.open()
        with mock.patch.object(audiodev, "_pace_sleep_ms", side_effect=AssertionError("waited")):
            with self.assertRaisesRegex(ValueError, "complete frames"):
                pcm.write(bytes(3))

    def test_write_raises_when_the_ring_never_drains(self):
        import audiodev

        class Closed(FakePCMOutput):
            def _write(self, buf):
                return 0

        pcm = pace_output(Closed(AudioFormat(44100, 2, 16)), queue_ms=10)
        pcm.open()
        sleeps = []
        with mock.patch.object(audiodev, "_pace_sleep_ms", sleeps.append):
            with self.assertRaisesRegex(OSError, "no write progress"):
                pcm.write(bytes(4000))
        self.assertEqual(1000, len(sleeps))

    def test_try_write_takes_only_what_fits(self):
        class Closed(FakePCMOutput):
            def _write(self, buf):
                return 0

        inner = Closed(AudioFormat(44100, 2, 16))
        pcm = pace_output(inner, queue_ms=10)
        pcm.open()
        took = pcm.try_write(bytes(4000))
        self.assertEqual(pcm._cap, took)
        self.assertEqual(0, pcm.try_write(bytes(400)))
        self.assertEqual(0, pcm.lost_bytes)

    def test_try_write_fills_the_ring_then_the_stash(self):
        class Ring(FakePCMOutput):
            def __init__(self, fmt, size):
                super().__init__(fmt)
                self.size = size

            def _write(self, buf):
                room = self.size - len(self.data)
                take = len(buf) if len(buf) < room else room
                take -= take % self.format.frame_size
                self.data.extend(buf[:take])
                return take

        inner = Ring(AudioFormat(44100, 2, 16), 2000)
        pcm = pace_output(inner, queue_ms=10)
        pcm.open()
        took = pcm.try_write(bytes(8000))
        self.assertEqual(2000 + pcm._cap, took)
        self.assertEqual(2000, len(inner.data))
        self.assertEqual(0, pcm.lost_bytes)

    def test_a_caller_keeping_the_rest_loses_nothing(self):
        # A speaker whose ring holds 85 ms and plays 20 ms a tick, fed 200 ms
        # bursts the way medialink.Intercom feeds it: try_write() what is
        # pending and keep what wasn't taken.
        fmt = AudioFormat(24000, 1, 16)

        class Speaker(FakePCMOutput):
            def __init__(self):
                super().__init__(fmt)
                self.queued = 0
                self.played = 0

            def queued_size(self):
                return self.queued

            def tick(self):
                n = min(self.queued, 960)
                self.queued -= n
                self.played += n

            def _write(self, buf):
                n = min(len(buf), 4080 - self.queued)
                n -= n % 2
                self.queued += n
                return n

        inner = Speaker()
        pcm = pace_output(inner, queue_ms=80)
        pcm.open()
        pending = b""
        sent = 0
        for i in range(400):
            if i < 150 and i % 10 == 0:
                pending += bytes(9600)
                sent += 9600
            took = pcm.try_write(pending)
            pending = pending[took:]
            inner.tick()
            pcm.service()
        self.assertEqual(b"", pending)
        self.assertEqual(sent, inner.played)
        self.assertEqual(0, pcm.lost_bytes)

    def test_write_copies_so_caller_may_reuse_the_buffer(self):
        class Closed(FakePCMOutput):
            def _write(self, buf):
                return 0

        class Open(FakePCMOutput):
            pass

        inner = Closed(AudioFormat(44100, 2, 16))
        pcm = pace_output(inner, queue_ms=80)
        pcm.open()
        buf = bytearray(b"\x11\x22" * 4)
        pcm.write(buf)
        buf[:] = b"\x00" * 8
        pcm._inner = Open(AudioFormat(44100, 2, 16))
        pcm.service()
        self.assertEqual(b"\x11\x22" * 4, bytes(pcm._inner.data))


if __name__ == "__main__":
    unittest.main()
