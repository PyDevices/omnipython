# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Browser Web Audio backend for PyScript (`audiodev` PCM devices)."""

try:
    import asyncio
except ImportError:  # pragma: no cover
    try:
        import uasyncio as asyncio
    except ImportError:
        asyncio = None

import boarddev

import sys
import time

try:
    from array import array
except ImportError:  # pragma: no cover
    array = None

from audiodev import AudioFormat, PCMInput, PCMOutput, check_latency
from audiodev.bytequeue import ByteQueue

try:
    from js import AudioContext, Object
except ImportError:  # pragma: no cover - non-browser import for tooling
    AudioContext = None
    Object = None

# PyScript's create_proxy, or Pyodide's own on a page without PyScript.
try:
    from pyscript.ffi import create_proxy
except ImportError:
    try:
        from pyodide.ffi import create_proxy
    except ImportError:  # pragma: no cover - non-browser import for tooling
        create_proxy = None

try:
    from js import Function as _JSFunction
except ImportError:  # pragma: no cover - non-browser import for tooling
    _JSFunction = None

try:
    from pyodide.ffi import to_js as _to_js
except ImportError:
    try:
        from pyscript.ffi import to_js as _to_js
    except ImportError:  # pragma: no cover - non-browser import for tooling
        _to_js = None


def _sleep_ms(milliseconds):
    if hasattr(time, "sleep_ms"):
        time.sleep_ms(milliseconds)
    else:
        time.sleep(milliseconds / 1000)


async def _asleep_ms(milliseconds):
    if hasattr(asyncio, "sleep_ms"):
        await asyncio.sleep_ms(milliseconds)
    else:
        await asyncio.sleep(milliseconds / 1000)


def _require_browser():
    if AudioContext is None or create_proxy is None:
        raise ImportError("web_audio needs a browser page: PyScript or Pyodide")


def _pcm16_to_f32(buf, channels):
    """Convert little-endian signed 16-bit interleaved PCM to float samples.

    Returns one flat interleaved list, each sample divided by 32768. This is
    the reference the browser path in `_fill_audio_buffer` must match.
    """
    return [sample / 32768.0 for sample in _pcm16_samples(buf)]


def _pcm16_samples(buf):
    """Signed 16-bit samples of *buf* in one bulk decode (no per-sample slicing)."""
    view = memoryview(buf)
    count = len(view) // 2
    raw = bytes(view[: count * 2])
    if array is not None:
        samples = array("h", raw)
        if _BIG_ENDIAN:
            samples.byteswap()
        return samples
    samples = []  # pragma: no cover - no array module
    for i in range(count):
        sample = int.from_bytes(raw[i * 2 : i * 2 + 2], "little")
        if sample >= 0x8000:
            sample -= 0x10000
        samples.append(sample)
    return samples


_BIG_ENDIAN = getattr(sys, "byteorder", "little") == "big"

# Fills an AudioBuffer from little-endian PCM16 bytes in one call: decode,
# divide by 32768 and de-interleave all happen in JS. A DataView reads at any
# byte offset, so the bytes need not be 2-aligned.
_FILL_JS = """
const dv = new DataView(u8.buffer, u8.byteOffset, u8.byteLength);
const frames = Math.floor(u8.byteLength / (2 * channels));
for (let c = 0; c < channels; c++) {
  const f = new Float32Array(frames);
  for (let i = 0, o = c * 2; i < frames; i++, o += 2 * channels) {
    f[i] = dv.getInt16(o, true) / 32768;
  }
  audioBuffer.copyToChannel(f, c);
}
return frames;
"""

_fill_js = None
_fill_js_failed = False


def _fill_js_function():
    global _fill_js, _fill_js_failed
    if _fill_js is None and not _fill_js_failed:
        try:
            _fill_js = _JSFunction.new("audioBuffer", "u8", "channels", _FILL_JS)
        except Exception:
            _fill_js_failed = True
    return _fill_js


def _fill_audio_buffer(audio_buffer, buf, channels):
    """Write interleaved PCM16 *buf* into *audio_buffer*, one channel each.

    In the browser this is one JS call over the whole buffer. Where that is
    not possible (no ``to_js``, or an FFI that cannot hand JS a typed array)
    it falls back to converting in Python, with the same result.
    """
    global _fill_js_failed
    view = memoryview(buf)
    if _JSFunction is not None and _to_js is not None and not _fill_js_failed:
        fill = _fill_js_function()
        if fill is not None:
            try:
                fill(audio_buffer, _to_js(view), channels)
                return
            except Exception:
                _fill_js_failed = True
    floats = _pcm16_to_f32(view, channels)
    frames = len(floats) // channels
    for channel in range(channels):
        channel_data = audio_buffer.getChannelData(channel)
        for i in range(frames):
            channel_data[i] = floats[i * channels + channel]


# The other way, for the microphone: an AudioBuffer's channels to
# interleaved little-endian PCM16 in one call. A channel the buffer doesn't
# have (stereo from a mono microphone) repeats the last one it has.
_CAPTURE_JS = """
const have = inputBuffer.numberOfChannels, frames = inputBuffer.length;
const out = new Uint8Array(frames * 2 * channels);
const dv = new DataView(out.buffer);
for (let c = 0; c < channels; c++) {
  const f = inputBuffer.getChannelData(Math.min(c, have - 1));
  for (let i = 0, o = c * 2; i < frames; i++, o += 2 * channels) {
    const s = Math.max(-1, Math.min(1, f[i]));
    dv.setInt16(o, Math.trunc(s * 32767), true);
  }
}
return out;
"""

_capture_js = None
_capture_js_failed = False


def _capture_pcm16(input_buffer, channels):
    """*input_buffer*'s audio as interleaved PCM16 bytes with *channels* channels.

    In the browser this is one JS call; where that isn't possible it converts
    in Python, with the same result.
    """
    global _capture_js, _capture_js_failed
    if _JSFunction is not None and not _capture_js_failed:
        try:
            if _capture_js is None:
                _capture_js = _JSFunction.new("inputBuffer", "channels", _CAPTURE_JS)
            data = _capture_js(input_buffer, channels)
            to_py = getattr(data, "to_py", None)  # Pyodide: one copy
            return bytes(to_py()) if to_py is not None else bytes(data)
        except Exception:
            _capture_js_failed = True
    have = int(input_buffer.numberOfChannels)
    blocks = []
    for c in range(channels):
        if c < have:
            blocks.append(_f32_to_pcm16(input_buffer.getChannelData(c)))
        else:
            blocks.append(blocks[-1])  # a mono microphone: the same on both sides
    return _interleave(blocks)


def _f32_to_pcm16(channel_data):
    """Convert a float32 channel (JS typed array / sequence) to PCM16 bytes."""
    length = len(channel_data)
    out = bytearray(length * 2)
    for i in range(length):
        sample = float(channel_data[i])
        if sample > 1.0:
            sample = 1.0
        elif sample < -1.0:
            sample = -1.0
        value = int(sample * 32767.0)
        out[i * 2 : i * 2 + 2] = value.to_bytes(2, "little", signed=True)
    return bytes(out)


def _interleave(blocks):
    """Interleave equal-length PCM16 blocks, one per channel, into frames."""
    channels = len(blocks)
    if channels == 1:
        return blocks[0]
    out = bytearray(len(blocks[0]) * channels)
    for c, block in enumerate(blocks):
        for i in range(0, len(block), 2):
            o = i * channels + 2 * c
            out[o : o + 2] = block[i : i + 2]
    return bytes(out)


def _await_js(value):
    """Resolve a JS Promise synchronously (used from ``open()``)."""
    if hasattr(value, "then") and not hasattr(value, "getTracks"):
        done = {"result": None, "error": None, "finished": False}

        def _ok(result):
            done["result"] = result
            done["finished"] = True

        def _err(error):
            done["error"] = error
            done["finished"] = True

        value.then(create_proxy(_ok), create_proxy(_err))
        while not done["finished"]:
            _sleep_ms(4)
        if done["error"] is not None:
            raise OSError(str(done["error"]))
        return done["result"]
    return value


def _new_audio_context(sample_rate):
    """Create an AudioContext; MicroPython JS FFI rejects keyword args to ``.new``."""
    if Object is not None:
        opts = Object.new()
        opts.sampleRate = int(sample_rate)
        return AudioContext.new(opts)
    return AudioContext.new()


# The speaker and microphone chosen for the page, the way the MicroPython
# page's runtime keeps them (`Module.omnipythonBridge`): route(way, deviceId)
# takes 'out' or 'in' and a deviceId from enumerateDevices, '' for the
# browser's default, and moves what plays or records now; routeError(way)
# hands back the last failure once, or null. Each `WebPCMOutput` has its own
# AudioContext, so every one open is moved; each `WebPCMInput` opens its
# microphone here, so the chosen one is the one it records from.
_ROUTER_JS = """
const route = {out: '', in: ''}, errors = {out: null, in: null};
const outs = new Set(), ins = new Set();
const sink = (ctx) => {
  if (!ctx.setSinkId || ctx.sinkId === route.out) return Promise.resolve();
  return ctx.setSinkId(route.out).catch((error) => {
    errors.out = "can't play on that speaker: " + (error && error.message || error);
  });
};
// The signal as the microphone gives it, as on the MicroPython page and a
// board: a browser's voice-call processing takes the page's own sound back
// out, gates quiet passages and rides the level.
const raw = {echoCancellation: false, noiseSuppression: false, autoGainControl: false};
const microphone = () => navigator.mediaDevices.getUserMedia(
  {audio: route.in ? {deviceId: {exact: route.in}, ...raw} : raw});
const swap = (input, stream) => {
  const source = input.ctx.createMediaStreamSource(stream);
  source.connect(input.processor);
  if (input.source) { try { input.source.disconnect(); } catch (_) {} }
  if (input.stream) for (const track of input.stream.getTracks()) track.stop();
  input.stream = stream;
  input.source = source;
};
const reopen = (input) => microphone().then((stream) => {
  if (ins.has(input)) swap(input, stream);
  else for (const track of stream.getTracks()) track.stop();
}, (error) => {
  errors.in = "can't record from that microphone: " + (error && error.message || error);
});
return {
  route: (way, deviceId) => {
    if (!(way in route)) return Promise.resolve();
    route[way] = deviceId || '';
    return Promise.all(Array.from(way === 'out' ? outs : ins, way === 'out' ? sink : reopen));
  },
  routeError: (way) => { const error = errors[way]; errors[way] = null; return error; },
  play: (ctx) => { outs.add(ctx); return sink(ctx); },
  stop: (ctx) => { outs.delete(ctx); },
  record: (ctx, processor) => microphone().then((stream) => {
    const input = {ctx, processor, stream: null, source: null};
    swap(input, stream);
    ins.add(input);
    return input;
  }),
  unrecord: (input) => {
    ins.delete(input);
    if (input.source) { try { input.source.disconnect(); } catch (_) {} }
    if (input.stream) for (const track of input.stream.getTracks()) track.stop();
    input.source = input.stream = null;
  },
};
"""

_router = []


def router():
    """The page's routing, with ``route(way, device_id)`` and ``routeError(way)``.

    It's what `audiodev.page_devices` moves the page's sound with in
    Pyodide, as the MicroPython page's runtime does it there: choosing a
    speaker moves every open output to it, and choosing a microphone moves an
    open input and is the one the next one opens.
    """
    _require_browser()
    if not _router:
        _router.append(_JSFunction.new(_ROUTER_JS)())
    return _router[0]


def _log_rejected(message, error):
    """Log a promise's rejection, which can be a JS object, as an exception."""
    if not isinstance(error, Exception):
        error = RuntimeError(str(error))
    boarddev.log("audiodev.web_audio", message, error, quiet=True)


def _try_resume_context(ctx, timeout_ms=80):
    """Best-effort AudioContext.resume(); never block forever (autoplay policy)."""
    if ctx is None or str(ctx.state) != "suspended":
        return str(getattr(ctx, "state", ""))
    try:
        pending = ctx.resume()
    except Exception as exc:
        boarddev.log("audiodev.web_audio", "Resuming browser audio failed.", exc, quiet=True)
        return str(ctx.state)
    if not (hasattr(pending, "then") and create_proxy is not None):
        return str(ctx.state)
    done = {"finished": False}

    def _ok(_result=None):
        done["finished"] = True

    def _err(error=None):
        done["finished"] = True
        _log_rejected("Resuming browser audio failed.", error)

    try:
        pending.then(create_proxy(_ok), create_proxy(_err))
    except Exception as exc:
        boarddev.log("audiodev.web_audio", "Watching browser audio resume failed.", exc, quiet=True)
        return str(ctx.state)
    start = time.time()
    while not done["finished"] and (time.time() - start) * 1000.0 < timeout_ms:
        _sleep_ms(4)
    return str(ctx.state)


_GESTURE_ARMED = False
_GESTURE_WAITING = []  # contexts to resume at the next tap or key


def _arm_resume_on_gesture(ctx):
    """Resume a suspended context on the next pointer/key event (autoplay unlock).

    Every context armed before that event is resumed by it, the speaker's
    and the microphone's alike, and one armed after it waits for the next.
    """
    global _GESTURE_ARMED
    if ctx is None or create_proxy is None:
        return
    if not any(c is ctx for c in _GESTURE_WAITING):
        _GESTURE_WAITING.append(ctx)
    if _GESTURE_ARMED:
        return
    try:
        from js import document
    except ImportError:
        return
    except Exception as exc:
        boarddev.log("audiodev.web_audio", "Loading the browser document failed.", exc, quiet=True)
        return

    def _err(error=None):
        _log_rejected("Resuming browser audio after a gesture failed.", error)

    def _on(_ev=None):
        global _GESTURE_ARMED
        _GESTURE_ARMED = False
        waiting = _GESTURE_WAITING[:]
        del _GESTURE_WAITING[:]
        for c in waiting:
            try:
                pending = c.resume()
                if hasattr(pending, "then"):
                    pending.then(None, create_proxy(_err))
            except Exception as exc:
                boarddev.log("audiodev.web_audio", "Resuming browser audio after a gesture failed.", exc, quiet=True)

    proxy = create_proxy(_on)
    opts = None
    if Object is not None:
        opts = Object.new()
        opts.once = True
    try:
        if opts is not None:
            document.addEventListener("pointerdown", proxy, opts)
            document.addEventListener("keydown", proxy, opts)
        else:
            document.addEventListener("pointerdown", proxy)
            document.addEventListener("keydown", proxy)
        _GESTURE_ARMED = True
    except Exception as exc:
        boarddev.log("audiodev.web_audio", "Installing audio unlock listeners failed.", exc, quiet=True)


class WebPCMOutput(PCMOutput):
    """Queued PCM playback via AudioContext + AudioBufferSourceNode."""

    def __init__(self, fmt, *, poll_ms=4):
        if fmt.bits != 16 or not fmt.signed or fmt.byteorder != "little":
            raise ValueError("web_audio playback requires signed 16-bit little-endian PCM")
        super().__init__(fmt)
        self.poll_ms = int(poll_ms)
        self._ctx = None
        self._next_time = 0.0
        self._sources = []

    def _open(self):
        _require_browser()
        if self._ctx is not None:
            return
        self._ctx = _new_audio_context(self.format.rate)
        router().play(self._ctx)  # to the speaker chosen for the page
        state = _try_resume_context(self._ctx)
        if state == "suspended":
            _arm_resume_on_gesture(self._ctx)
            boarddev.log("audiodev.web_audio", "AudioContext suspended. Click or tap the page to hear audio.")
        self._next_time = float(self._ctx.currentTime)

    def locked(self):
        """True while the browser keeps the context suspended.

        `AudioOut` holds a sample until this turns False, so nothing is
        queued onto a clock that is not running. A click or key press
        resumes the context (armed in ``open()``).
        """
        return self._ctx is not None and str(self._ctx.state) == "suspended"

    def _write(self, buf):
        frames = len(buf) // self.format.frame_size
        if frames <= 0:
            return 0
        audio_buffer = self._ctx.createBuffer(
            self.format.channels,
            frames,
            self.format.rate,
        )
        _fill_audio_buffer(audio_buffer, buf, self.format.channels)
        source = self._ctx.createBufferSource()
        source.buffer = audio_buffer
        source.connect(self._ctx.destination)
        start_at = self._next_time
        now = float(self._ctx.currentTime)
        if start_at < now:
            start_at = now
        source.start(start_at)
        self._next_time = start_at + frames / float(self.format.rate)
        self._sources.append(source)
        return len(buf)

    async def _awrite(self, buf):
        await _asleep_ms(0)
        return self._write(buf)

    def _drain(self):
        # Autoplay policy can leave the context suspended; currentTime then
        # never advances and a naive wait would spin forever on WASM.
        if str(self._ctx.state) != "running":
            _try_resume_context(self._ctx)
            _arm_resume_on_gesture(self._ctx)
        if str(self._ctx.state) != "running":
            # Keep scheduled buffers alive for wall-clock duration so a later
            # user gesture can resume and play them before close().
            remaining = max(0.0, self._next_time - float(self._ctx.currentTime))
            if remaining > 0:
                _sleep_ms(int(remaining * 1000.0) + 100)
            return
        remaining = self._next_time - float(self._ctx.currentTime)
        if remaining <= 0:
            return
        deadline = time.time() + remaining + 0.5
        while float(self._ctx.currentTime) < self._next_time:
            if str(self._ctx.state) != "running" or time.time() > deadline:
                break
            _sleep_ms(self.poll_ms)

    async def _adrain(self):
        if str(self._ctx.state) != "running":
            _try_resume_context(self._ctx)
            _arm_resume_on_gesture(self._ctx)
        if str(self._ctx.state) != "running":
            remaining = max(0.0, self._next_time - float(self._ctx.currentTime))
            if remaining > 0:
                await _asleep_ms(int(remaining * 1000.0) + 100)
            return
        remaining = self._next_time - float(self._ctx.currentTime)
        if remaining <= 0:
            return
        deadline = time.time() + remaining + 0.5
        while float(self._ctx.currentTime) < self._next_time:
            if str(self._ctx.state) != "running" or time.time() > deadline:
                break
            await _asleep_ms(self.poll_ms)

    def _close(self):
        for source in self._sources:
            try:
                source.stop()
            except Exception:
                pass
        self._sources = []
        if self._ctx is not None:
            router().stop(self._ctx)
            try:
                self._ctx.close()
            except Exception:
                pass
            self._ctx = None


class WebPCMInput(PCMInput):
    """Microphone capture via getUserMedia + ScriptProcessorNode.

    Mono or stereo. A stereo format from a mono microphone (most of them)
    carries the one channel on both sides.
    """

    def __init__(self, fmt, *, poll_ms=4, queue_ms=500, samples=2048):
        if fmt.bits != 16 or not fmt.signed or fmt.byteorder != "little":
            raise ValueError("web_audio capture requires signed 16-bit little-endian PCM")
        if fmt.channels not in (1, 2):
            raise ValueError("web_audio capture takes mono or stereo PCM, not %d channels" % fmt.channels)
        super().__init__(fmt)
        self.poll_ms = int(poll_ms)
        self.samples = int(samples)
        self._queue_limit = max(
            fmt.frame_size,
            fmt.rate * fmt.frame_size * int(queue_ms) // 1000,
        )
        self._ctx = None
        self._input = None  # the router's microphone: its stream and source
        self._processor = None
        self._proxy = None
        # A callback past the limit drops the oldest whole frames.
        self._pending = ByteQueue(self._queue_limit + fmt.frame_size)

    def _on_audio(self, event):
        pcm = memoryview(_capture_pcm16(event.inputBuffer, self.format.channels))
        overflow = len(self._pending) + len(pcm) - self._queue_limit
        if overflow > 0:
            drop = overflow - (overflow % self.format.frame_size)
            old = self._pending.consume(drop)
            if drop > old:
                pcm = pcm[drop - old :]
        self._pending.write(pcm)

    def _open(self):
        _require_browser()
        if self._ctx is not None:
            return
        self._ctx = _new_audio_context(self.format.rate)
        _try_resume_context(self._ctx)
        self._processor = self._ctx.createScriptProcessor(self.samples, self.format.channels, 1)
        self._proxy = create_proxy(self._on_audio)
        self._processor.onaudioprocess = self._proxy
        self._processor.connect(self._ctx.destination)
        try:
            # The microphone chosen for the page, and the one it moves to
            # when another is chosen while this records.
            self._input = _await_js(router().record(self._ctx, self._processor))
        except BaseException:
            self._close()
            raise

    def _ready(self, buf):
        count = min(len(buf), len(self._pending))
        return count - count % self.format.frame_size

    def _readinto(self, buf):
        """What has come, without waiting: 0 when nothing has, as the
        MicroPython page's input does. The blocks come on the browser's
        event loop, which a read that waited could keep from running."""
        count = self._ready(buf)
        if count <= 0:
            if str(self._ctx.state) != "running":
                _arm_resume_on_gesture(self._ctx)  # it starts at the next tap
            return 0
        return self._pending.readinto(buf, count)

    async def _areadinto(self, buf):
        while True:
            count = self._ready(buf)
            if count > 0:
                return self._pending.readinto(buf, count)
            await _asleep_ms(self.poll_ms)

    def _close(self):
        if self._processor is not None:
            try:
                self._processor.disconnect()
            except Exception:
                pass
            self._processor.onaudioprocess = None
            self._processor = None
        if self._proxy is not None:
            try:
                self._proxy.destroy()
            except Exception:
                pass
            self._proxy = None
        if self._input is not None:
            router().unrecord(self._input)  # lets the microphone go
            self._input = None
        if self._ctx is not None:
            try:
                self._ctx.close()
            except Exception:
                pass
            self._ctx = None
        self._pending.clear()


def pcm_out(format=None, *, latency=None, poll_ms=4):
    """Create a Web Audio-backed `PCMOutput` (PyScript).

    ``latency`` is accepted for portability and validated, but every profile
    behaves the same here: playback schedules each buffer onto the
    ``AudioContext`` timeline as it arrives, so there is no queue or coalescing
    window to shorten. Web Audio is already at the "low" profile.
    """
    check_latency(latency)
    fmt = format or AudioFormat(24000, 1, 16)
    return WebPCMOutput(fmt, poll_ms=poll_ms)


def pcm_in(format=None, *, latency=None, poll_ms=4, queue_ms=500, samples=None):
    """Create a Web Audio-backed `PCMInput` via getUserMedia (PyScript).

    ``samples`` is the ``ScriptProcessorNode`` block size, which the browser
    rounds to a power of two. The ``"low"`` profile asks for a smaller block.
    """
    check_latency(latency)
    if samples is None:
        samples = 512 if latency == "low" else 2048
    fmt = format or AudioFormat(24000, 1, 16)
    return WebPCMInput(
        fmt,
        poll_ms=poll_ms,
        queue_ms=queue_ms,
        samples=samples,
    )
