# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""PCM16-to-float conversion in ``audiodev.web_audio``.

The conversion runs as one JS call in the browser and in Python elsewhere.
Both must give exactly what the original per-sample loop gave: each sample
divided by 32768, de-interleaved one channel per ``AudioBuffer`` channel.
"""

import json
import random
import shutil
import struct
import subprocess
import unittest
from unittest import mock

import _env  # noqa: F401

from audiodev import AudioFormat, web_audio


def _reference_f32(buf):
    """The per-sample conversion web_audio shipped before it was vectorised."""
    view = memoryview(buf)
    samples = len(view) // 2
    floats = [0.0] * samples
    for i in range(samples):
        sample = int.from_bytes(view[i * 2 : i * 2 + 2], "little")
        if sample >= 0x8000:
            sample -= 0x10000
        floats[i] = sample / 32768.0
    return floats


def _reference_channels(buf, channels):
    floats = _reference_f32(buf)
    frames = len(floats) // channels
    return [[floats[i * channels + c] for i in range(frames)] for c in range(channels)]


def _f32(values):
    """Round doubles to float32, as storing into a Float32Array does."""
    fmt = f"<{len(values)}f"
    return list(struct.unpack(fmt, struct.pack(fmt, *values)))


def _pcm(frames, channels, seed):
    rng = random.Random(seed)
    edge = [-32768, -32767, -1, 0, 1, 32766, 32767]
    values = edge + [rng.randint(-32768, 32767) for _ in range(frames * channels - len(edge))]
    return struct.pack(f"<{len(values)}h", *values)


class FakeAudioBuffer:
    def __init__(self, channels, frames):
        self.data = [[0.0] * frames for _ in range(channels)]

    def getChannelData(self, channel):
        return self.data[channel]


class FakeContext:
    currentTime = 0.0
    destination = object()

    def __init__(self):
        self.buffers = []

    def createBuffer(self, channels, frames, rate):
        buf = FakeAudioBuffer(channels, frames)
        self.buffers.append((channels, frames, rate, buf))
        return buf

    def createBufferSource(self):
        return mock.Mock()


class TestPythonConversion(unittest.TestCase):
    def test_flat_floats_match_reference(self):
        for channels in (1, 2):
            pcm = _pcm(300, channels, seed=channels)
            self.assertEqual(_reference_f32(pcm), web_audio._pcm16_to_f32(pcm, channels))

    def test_odd_trailing_byte_ignored(self):
        pcm = _pcm(10, 1, seed=3) + b"\x7f"
        self.assertEqual(_reference_f32(pcm), web_audio._pcm16_to_f32(pcm, 1))

    def test_fallback_fill_matches_reference(self):
        for channels in (1, 2):
            pcm = _pcm(257, channels, seed=10 + channels)
            target = FakeAudioBuffer(channels, 257)
            with mock.patch.object(web_audio, "_JSFunction", None):
                web_audio._fill_audio_buffer(target, memoryview(pcm), channels)
            self.assertEqual(_reference_channels(pcm, channels), target.data)

    def test_write_builds_one_buffer_per_write(self):
        for channels in (1, 2):
            fmt = AudioFormat(48000, channels, 16)
            out = web_audio.WebPCMOutput(fmt)
            out._ctx = FakeContext()
            pcm = _pcm(128, channels, seed=20 + channels)
            with mock.patch.object(web_audio, "_JSFunction", None):
                self.assertEqual(len(pcm), out._write(memoryview(pcm)))
            ((got_channels, frames, rate, target),) = out._ctx.buffers
            self.assertEqual((channels, 128, 48000), (got_channels, frames, rate))
            self.assertEqual(_reference_channels(pcm, channels), target.data)


class TestBrowserPath(unittest.TestCase):
    def setUp(self):
        web_audio._fill_js = None
        web_audio._fill_js_failed = False
        self.addCleanup(setattr, web_audio, "_fill_js", None)
        self.addCleanup(setattr, web_audio, "_fill_js_failed", False)

    def test_one_js_call_per_buffer(self):
        calls = []
        fake_function = mock.Mock()
        fake_function.new.return_value = lambda *args: calls.append(args)
        pcm = _pcm(256, 2, seed=5)
        target = FakeAudioBuffer(2, 256)
        with mock.patch.object(web_audio, "_JSFunction", fake_function), mock.patch.object(
            web_audio, "_to_js", lambda view: ("u8", bytes(view))
        ):
            web_audio._fill_audio_buffer(target, memoryview(pcm), 2)
            web_audio._fill_audio_buffer(target, memoryview(pcm), 2)
        self.assertEqual(1, fake_function.new.call_count)
        self.assertEqual([(target, ("u8", pcm), 2)] * 2, calls)

    def test_js_failure_falls_back_once_and_stays_off(self):
        fake_function = mock.Mock()

        def broken(*_args):
            raise TypeError("FFI cannot pass a typed array")

        fake_function.new.return_value = broken
        pcm = _pcm(64, 1, seed=6)
        with mock.patch.object(web_audio, "_JSFunction", fake_function), mock.patch.object(
            web_audio, "_to_js", lambda view: view
        ):
            for _ in range(2):
                target = FakeAudioBuffer(1, 64)
                web_audio._fill_audio_buffer(target, memoryview(pcm), 1)
                self.assertEqual(_reference_channels(pcm, 1), target.data)
        self.assertTrue(web_audio._fill_js_failed)

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_js_source_matches_reference(self):
        """Run the exact JS body under node, at an odd byte offset too."""
        script = """
const input = JSON.parse(require("fs").readFileSync(0, "utf8"));
const fill = new Function("audioBuffer", "u8", "channels", input.src);
const out = [];
for (const c of input.cases) {
  const raw = Buffer.from(c.hex, "hex");
  const backing = new Uint8Array(raw.length + 1);
  backing.set(raw, 1);
  const u8 = backing.subarray(1);
  const chans = [];
  const ab = { copyToChannel(f, ch) { chans[ch] = Array.from(f); } };
  const frames = fill(ab, u8, c.channels);
  out.push({ frames, chans });
}
process.stdout.write(JSON.stringify(out));
"""
        cases = [(1, _pcm(300, 1, seed=7)), (2, _pcm(300, 2, seed=8))]
        payload = {
            "src": web_audio._FILL_JS,
            "cases": [{"channels": ch, "hex": pcm.hex()} for ch, pcm in cases],
        }
        result = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            timeout=60,
            check=True,
        )
        got = json.loads(result.stdout)
        for (channels, pcm), case in zip(cases, got):
            self.assertEqual(300, case["frames"])
            expected = [_f32(chan) for chan in _reference_channels(pcm, channels)]
            self.assertEqual(expected, case["chans"])


class LockedTests(unittest.TestCase):
    """``locked()`` is what lets `AudioOut` hold a sample until the click."""

    def output(self, state):
        out = web_audio.WebPCMOutput(AudioFormat(24000, 1, 16))
        out._ctx = mock.Mock(state=state)
        return out

    def test_a_suspended_context_is_locked(self):
        self.assertTrue(self.output("suspended").locked())

    def test_a_running_context_is_not(self):
        self.assertFalse(self.output("running").locked())

    def test_no_context_yet_is_not(self):
        self.assertFalse(web_audio.WebPCMOutput(AudioFormat(24000, 1, 16)).locked())



class FakeInputBuffer:
    def __init__(self, channels):
        self.data = channels
        self.numberOfChannels = len(channels)
        self.length = len(channels[0])

    def getChannelData(self, channel):
        return self.data[channel]


class TestCapture(unittest.TestCase):
    def test_python_capture_mono_and_stereo(self):
        left = [0.0, 0.5, -0.5, 1.5, -1.5]
        right = [0.25, -0.25, 0.0, 1.0, -1.0]
        with mock.patch.object(web_audio, "_JSFunction", None):
            mono = web_audio._capture_pcm16(FakeInputBuffer([left]), 1)
            stereo = web_audio._capture_pcm16(FakeInputBuffer([left, right]), 2)
            doubled = web_audio._capture_pcm16(FakeInputBuffer([left]), 2)
        l16 = [0, 16383, -16383, 32767, -32767]
        r16 = [8191, -8191, 0, 32767, -32767]
        self.assertEqual(struct.pack("<5h", *l16), mono)
        self.assertEqual(struct.pack("<10h", *[v for pair in zip(l16, r16) for v in pair]), stereo)
        # A mono microphone carries its one channel on both sides of a stereo format.
        self.assertEqual(struct.pack("<10h", *[v for v in l16 for _ in (0, 1)]), doubled)

    def test_stereo_capture_is_accepted(self):
        web_audio.WebPCMInput(AudioFormat(48000, 2, 16))
        with self.assertRaises(ValueError):
            web_audio.WebPCMInput(AudioFormat(48000, 3, 16))

    def test_read_does_not_wait_for_the_next_block(self):
        mic = web_audio.WebPCMInput(AudioFormat(48000, 1, 16))
        mic._ctx = mock.Mock(state="running")
        buf = bytearray(64)
        self.assertEqual(0, mic._readinto(buf))
        mic._pending.write(b"\x01\x00" * 8)
        self.assertEqual(16, mic._readinto(buf))
        self.assertEqual(0, mic._readinto(buf))


_ROUTER_SCRIPT = """
const src = require("fs").readFileSync(0, "utf8");
const log = [];
let failSink = false, micCount = 0;
// node has a navigator of its own, which plain assignment doesn't replace.
Object.defineProperty(globalThis, "navigator", {configurable: true, value: {mediaDevices: {getUserMedia: async (c) => {
  log.push("gum " + JSON.stringify(c.audio));
  const name = "stream" + (++micCount);
  return {name, getTracks: () => [{stop: () => log.push("stop " + name)}]};
}}}});
const context = (name) => ({
  name, sinkId: "",
  async setSinkId(id) {
    if (failSink) throw new Error("no such speaker");
    this.sinkId = id; log.push(name + " sink " + id);
  },
  createMediaStreamSource(stream) {
    return {connect: (to) => log.push(stream.name + " -> " + to), disconnect: () => log.push(stream.name + " off")};
  },
});
(async () => {
  const r = new Function(src)();
  const a = context("a"), b = context("b"), m = context("m");
  await r.play(a);
  await r.route("out", "hp");
  await r.play(b);
  r.stop(a);
  await r.route("out", "spk");
  failSink = true;
  await r.route("out", "gone");
  log.push("error " + r.routeError("out"));
  log.push("again " + r.routeError("out"));
  await r.route("in", "mic");
  const input = await r.record(m, "proc");
  await r.route("in", "usb");
  r.unrecord(input);
  await r.route("in", "");
  log.push("in error " + r.routeError("in"));
  process.stdout.write(JSON.stringify(log));
})();
"""


class RouterTests(unittest.TestCase):
    """The page's routing in Pyodide, which `audiodev.page_devices` drives."""

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_choices_move_what_plays_and_records(self):
        result = subprocess.run(
            ["node", "-e", _ROUTER_SCRIPT],
            input=web_audio._ROUTER_JS,
            capture_output=True,
            text=True,
            timeout=60,
            check=True,
        )
        self.assertEqual(
            [
                # The default needs no move; a speaker chosen moves what plays,
                # and one opened later starts there.
                "a sink hp",
                "b sink hp",
                # A closed output isn't moved again.
                "b sink spk",
                "error can't play on that speaker: no such speaker",
                "again null",
                # The microphone chosen before it opens is the one it opens, raw,
                # and choosing another moves it, letting the first go.
                'gum {"deviceId":{"exact":"mic"},"echoCancellation":false,"noiseSuppression":false,"autoGainControl":false}',
                "stream1 -> proc",
                'gum {"deviceId":{"exact":"usb"},"echoCancellation":false,"noiseSuppression":false,"autoGainControl":false}',
                "stream2 -> proc",
                "stream1 off",
                "stop stream1",
                "stream2 off",
                "stop stream2",
                # Once it's closed, choosing opens nothing.
                "in error null",
            ],
            json.loads(result.stdout),
        )


if __name__ == "__main__":
    unittest.main()
