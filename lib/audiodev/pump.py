# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Drive sample playback through the native audio pump.

`AudioOut <audiodev.sample_out.AudioOut>` selects the pump at construction
when `available` is true, unless the caller specifies ``pump=False``.
Without a pump, the player pulls the graph on the interpreter thread.
A pump that refuses or faults raises `AudioPumpError`. Use `available`
before asking for an optional feature such as a recording tap.

There is exactly **one** pump: one C task, one I2S channel. So there is one
`Pump` here too, reached through `owner`, and it is what
arbitrates between an `AudioOut <audiodev.sample_out.AudioOut>` graph and a
`PCMOutput <audiodev.PCMOutput>` stream that both want to sound. Two clients get
a root ``audiomixer.Mixer`` built for them and the pump is retargeted onto
it; one client is pulled with nothing in the way, which is why a single
player's PCM is byte-identical to the old path's.

Choose a driver for the output and the thread that feeds it.

``RingDriver``
    The desktop (unix, and anything else whose driver has no ``i2s_start``).
    The pump
    fills a RAM ring; `Pump.next_block` drains it on the interpreter
    thread and hands the bytes to the existing push transport. The DSP leaves
    the interpreter thread; the byte-shovelling stays. Nothing on a desktop
    paces the pump, so this driver parks it between ticks -- see
    `RingDriver.produce`.

``ServiceDriver``
    WebAssembly and CPython, where the pump has no thread of its own.
    ``audiopump.service()`` runs the same loop on the interpreter thread,
    filling the same ring, and the audio is byte-identical to the unix
    build's. What changes is that the ring is
    look-ahead rather than slack: a tick of T milliseconds needs a ring
    longer than T.

``BusioDriver``
    On ESP32, the graph goes to the native ``I2SOut`` built from the board's
    `I2SWire <audiodev.I2SWire>`. The output owns the channel, converts anything
    that is not signed 16-bit on the pump's thread, retunes the bus to the
    sample's rate and sizes the DMA descriptor in time. ``audiodev`` writes no
    PCM, opens no peripheral, and is left holding the policy -- the codec, two
    clients, a file, the fault sentence.

    Windows uses it too, when the interpreter can play to the computer's
    speaker itself (`speaker`). The output is then built on a `SpeakerWire`,
    and the pump writes every block straight into WASAPI on its own thread,
    with no Python between the graph and the device.

``FixedI2SDriver``
    For a fixed-rate instrument that needs an exact DMA ring and handles
    codec power itself. Check ``available("FixedI2SDriver")`` first.

`Pump.died` decodes the pump's status words. On a pump fault, `AudioOut`
stops playback and raises `audiodev.AudioPumpError` with that reason.
"""

# audiopump's Python-facing names that this module needs. A module called
# "audiopump" that lacks them is not the pump -- MicroPython's unix port puts
# the working directory on sys.path, so `import audiopump` in the workspace
# root finds the *checkout directory* as a namespace package and succeeds.
# Importability is not the test; `spawn` is.
_REQUIRED = ("spawn", "shutdown", "running", "retarget", "drain", "park")

_BLOCKS_FOREVER = 0x7FFFFFFF

# How long produce() waits for a pump that has not made its first block, and
# how it waits. It used to spin 20 000 drains and nothing else, and that spin
# was the race behind omnipython#56: on a loaded machine the pump thread often
# shares a core with the interpreter, and a thread that never gives the core
# up is exactly what keeps the pump from running. Pinned to one core, 303 of
# those spins in ten probe runs ended with the pump still at block 0. A round
# of `lifecycle.py` gives the pump five of these waits, and when all five went
# by without it the round played nothing. So: a short spin for the usual case
# (the pump is on another core and a few microseconds away), then sleep in
# small steps, which hands the core over, until the deadline.
_FIRST_BLOCK_SPINS = 200
_FIRST_BLOCK_WAIT_US = 20000
_FIRST_BLOCK_STEP_US = 100

import boarddev

import struct
import sys
from audiodev import PCMInput, PCMOutput

try:
    from time import sleep_ms as _sleep_ms
except ImportError:  # CPython, CircuitPython
    import time as _time_ms

    def _sleep_ms(ms):
        _time_ms.sleep(ms / 1000)

try:
    import asyncio as _asyncio
except ImportError:  # pragma: no cover
    _asyncio = None


async def _async_sleep_ms(ms):
    if hasattr(_asyncio, "sleep_ms"):
        await _asyncio.sleep_ms(ms)
    else:
        await _asyncio.sleep(ms / 1000)


try:
    from time import sleep_us as _sleep_us
    from time import ticks_diff as _ticks_diff
    from time import ticks_us as _ticks_us
except ImportError:  # CPython, CircuitPython
    import time as _time

    def _sleep_us(us):
        _time.sleep(us / 1000000)

    def _ticks_us():
        return _time.monotonic_ns() // 1000

    def _ticks_diff(a, b):
        return a - b

# audiocore.get_buffer()'s result codes, repeated here so this module does not
# have to import sample_out (which imports it the other way round).
GET_BUFFER_DONE = 0
GET_BUFFER_MORE_DATA = 1

# What the pump publishes when it stops on its own. Word 5 is its own reason
# for leaving the loop; word 24 is the code audiodsp's funnel left behind.
_ERRORS = {
    1: "a node in the graph returned no buffer",
    2: "a node in the graph returned a null buffer",
    3: "the source ran out",
    4: "the graph's memory was re-used under it",
    5: "a node in the graph faulted",
    6: "the output it was writing to closed",
}
_FAULTS = {
    1: "something in the chain is not an audio node",
    2: "something in the chain was released while it was playing",
    3: "a file-backed source cannot be pulled by the pump",
    4: "a read that would have raised inside the pull",
}

#: `_ERRORS` code 3. Not a failure: it is the loop saying the graph ended,
#: which is what a short sample does the moment it has been pulled.
_ERROR_SOURCE_RAN_OUT = 3
SOURCE_RAN_OUT = _ERRORS[_ERROR_SOURCE_RAN_OUT]

#: What `Pump.died` says when the pump stopped and nothing went wrong: its own
#: stop was asked for (``audiopump.stop()``), or its block count ran out.
STOPPED = "the pump was stopped"
#: What `Pump.died` says when the output the pump wrote to was closed under
#: it. On a Bluetooth source that means another output was chosen.
OUTPUT_CLOSED = _ERRORS[6]


class StartFailed(RuntimeError):
    """The pump did not take a graph THIS TIME.

    Separate from every other refusal on purpose. "This build cannot pump a
    file-backed source" is a property of the graph and will be true again in a
    millisecond; "the thread lost a race with a busy CPU" is a property of the
    afternoon, and making the second one sticky turns a transient loss into a
    process that never uses the pump again (omnipython#52).
    """


def _why_not_running(mod, status):
    """Why a just-spawned pump is not running, as a sentence, or None.

    **"Not running" is not the same as "did not start", and the difference is
    the whole of omnipython#52.** `audiopump.running()` is
    `live && !finished`, and `live` is set on the CALLING thread before
    `spawn()` returns -- so what this can catch is a pump that has already
    *finished*. Under load that is exactly what happens: a 0.05 s RawSample is
    one block, and the pump thread can pull it, reach the end of the source
    and leave the loop before the interpreter is scheduled again. Measured
    2026-09-22 under seven busy loops sharing one core: `blocks 1, bytes 9600,
    error 3` -- the pump did the entire job, and the check called it a failure.

    So ask the status block rather than the clock. A fault or a real error is
    a failure; a loop that pulled something, or that ran out of source, did
    its job; only a pump that left no trace at all never started.
    """
    w = struct.unpack("<%dQ" % mod.STATUS_WORDS, status)
    blocks, error, fault = w[0], w[5], w[24]
    if fault:
        return _FAULTS.get(fault) or "the pump faulted (%d)" % fault
    if error and error != _ERROR_SOURCE_RAN_OUT:
        return _ERRORS.get(error) or "the pump stopped (error %d)" % error
    if blocks or error == _ERROR_SOURCE_RAN_OUT:
        return None
    return "the pump would not start"


# Sources that read through the VFS or a stream inside get_buffer(). The pump
# refuses them by type name in C (spawn() raises); the same names are here so
# a caller can ask *before* it builds anything, and so AudioOut knows to put a
# Prefetch in front instead of giving up.
FILE_BACKED = ("WaveFile", "MP3Decoder", "VorbisDecoder")

_audiopump = None
_samples_only = None
_looked = False
_driver = None
_driver_looked = False
_busio = None
_busio_looked = False
_dac = None
_dac_looked = False


def module():
    """The ``audiopump`` C module, or None. Imported once, checked properly."""
    global _audiopump, _samples_only, _looked
    if _looked:
        return _audiopump
    _looked = True
    _samples_only = None
    try:
        import audiopump as mod
    except ImportError:
        return None
    for name in _REQUIRED:
        if not hasattr(mod, name):
            # CircuitPython pulls samples itself. Its Ring and resampler are
            # usable even though there is no playback loop to hand a graph to.
            _samples_only = mod
            return None
    _audiopump = mod
    return mod


def driver():
    """The ``_audioif`` C module -- the pump's platform driver -- or None.

    The pump is two halves. ``audiopump`` is the portable engine and ships
    with audiodsp on every port; ``_audioif`` is the hardware, and it exists
    only where there is hardware to drive. The I2S channel, the microphone
    ``Input`` and the round-trip probe are ITS names, not the engine's.

    Private by convention, as the underscore says: ``audiodev`` is the public
    face, and nothing outside this module should import it.
    """
    global _driver, _driver_looked
    if _driver_looked:
        return _driver
    _driver_looked = True
    try:
        import _audioif as mod
    except ImportError:
        return None
    _driver = mod
    return mod


def _utility_output(name):
    # Ports publish only the drivers they have. Older builds can have
    # audioutility for DSP alone.
    try:
        import audioutility
    except ImportError:
        return None
    return audioutility if hasattr(audioutility, name) else None


def busio():
    """Return the module providing ``I2SOut``, or None.

    Prefer ``audioutility``. Older firmware uses ``audiobusio``.
    """
    global _busio, _busio_looked
    if _busio_looked:
        return _busio
    _busio_looked = True
    _busio = _utility_output("I2SOut")
    if _busio is None:
        try:
            import audiobusio
        except ImportError:
            return None
        if hasattr(audiobusio, "I2SOut"):
            _busio = audiobusio
    return _busio


def dac():
    """Return the module providing the DAC's ``AudioOut``, or None.

    Prefer ``audioutility``. Older firmware uses ``audioio``.
    """
    global _dac, _dac_looked
    if _dac_looked:
        return _dac
    _dac_looked = True
    _dac = _utility_output("AudioOut")
    if _dac is None:
        try:
            import audioio
        except ImportError:
            return None
        if hasattr(audioio, "AudioOut"):
            _dac = audioio
    return _dac


def driver_name():
    """Which platform driver the engine bound: esp32, pthread, win32, none.

    "none" on a build with no driver linked -- WebAssembly, and anything that
    shipped the engine without the hardware half. That build still pumps;
    ``threaded()`` is False and ``audiopump.service()`` drives the loop.
    """
    mod = module()
    if mod is None or not hasattr(mod, "driver"):
        return "none"
    return mod.driver()


def _feature(name):
    mod = module()
    if mod is None and name in ("Ring", "DriftResampler", "Tap"):
        mod = _samples_only
    return getattr(mod, name, None) if mod is not None else None


def _require(name):
    feature = _feature(name)
    if feature is None:
        raise RuntimeError("this build has no audio pump support for %s" % name)
    return feature


def _native_renderer():
    # CircuitPython can pull a sample directly without a playback engine.
    if module() is None:
        return getattr(_samples_only, "_OfflineRenderer", None)
    return None


def available(feature=None):
    """True for a usable pump, or for a feature such as ``"Ring"`` or ``"Decode"``."""
    if feature is None:
        return module() is not None
    if feature == "FixedI2SDriver":
        return available() and hasattr(driver(), "i2s_start")
    if feature == "OfflineRenderer":
        return _native_renderer() is not None or (
            _feature("pull") is not None and _feature("STATUS_BYTES") is not None
        )
    return _feature(feature) is not None


def Ring(*, sample_rate=48000, channel_count=2, frames=256, capacity=4):
    """Make a signed 16-bit audio sample that accepts PCM with ``write()``.

    ``frames`` sets the block size and ``capacity`` counts blocks. The
    native sample can also take a USB stream directly.
    """
    return _require("Ring")(sample_rate=sample_rate, channel_count=channel_count,
                            frames=frames, capacity=capacity)


def DriftResampler(ring, *, sample_rate=None, target=None, max_ppm=1000,
                   bandwidth=None):
    """Play a `Ring` filled on another clock, keeping ``target`` frames queued."""
    return _require("DriftResampler")(ring, sample_rate=sample_rate, target=target,
                                     max_ppm=max_ppm, bandwidth=bandwidth)


def Tap(*, frames=2048, channel_count=2):
    """Keep the latest signed 16-bit output frames for a meter or recorder."""
    return _require("Tap")(frames=frames, channel_count=channel_count)


_CURRENT_TAP = object()


def tap(probe=_CURRENT_TAP):
    """Read the current `Tap`, attach one, or detach it with None."""
    set_tap = _require("tap")
    return set_tap() if probe is _CURRENT_TAP else set_tap(probe)


def running():
    """True while the engine is pulling a graph, whoever started it."""
    if _native_renderer() is not None:
        return False
    return _require("running")()


def park(timeout_us=100000):
    """Hold the graph at a block boundary. False means the wait timed out."""
    hold = _require("park")
    _require("unpark")  # Never request a hold we can't release.
    return hold(timeout_us)


def unpark():
    """Release a hold or withdraw a pending `park` request."""
    _require("unpark")()


def lock_stats():
    """Return lock counts and wait times for the pump and control thread."""
    return _require("lock_stats")()


class OfflineRenderer:
    """Render one block at a time while no player owns the pump.

    Set ``ring_bytes`` to fit one block of the largest graph you will pull.
    The minimum is 64 bytes. CircuitPython copies directly into your buffer
    and uses this size as a limit.
    """

    def __init__(self, ring_bytes):
        native = _native_renderer()
        self._native = native(ring_bytes) if native is not None else None
        if self._native is not None:
            return
        self._pull = _require("pull")
        self._drain = _require("drain")
        self._status = bytearray(_require("STATUS_BYTES"))
        self._ring = bytearray(max(64, ring_bytes))

    def pull_into(self, sample, into):
        """Render one block and return the bytes copied into ``into``.

        Give it space for a full block. Any excess is lost on the next pull.
        """
        # A synchronous pull replaces the engine's only graph and output
        # ring. A player that just finished can still have audio to drain.
        if running() or (_owner is not None and _owner.clients()):
            raise RuntimeError("stop playback before rendering offline")
        if self._native is not None:
            return self._native.pull_into(sample, into)
        self._pull(sample, 1, self._status, None, self._ring)
        got = self._drain(into)
        if not got:
            # The loop reports errors in the status block. A short scratch
            # ring drops the whole block, which would look like end of input.
            if struct.unpack_from("<Q", self._status, 10 * 8)[0]:
                raise ValueError("the offline ring is smaller than one block")
            why = _why_not_running(module(), self._status)
            if why:
                raise RuntimeError(why)
        return got


def on_board():
    """True when the pump owns a peripheral, rather than a ring.

    That is an I2S channel on esp32 and a DAC on an STM32H7. Asked of the
    DRIVER, not the engine: the engine is the same code on every port and
    has no idea whether there is a peripheral behind it.
    """
    mod = driver()
    return mod is not None and (hasattr(mod, "i2s_start")
                                or hasattr(mod, "dac_stats"))


def speaker():
    """True when the pump can play to the computer's speaker itself.

    Windows: ``I2SOut(..., sink="wasapi")`` opens the default
    speaker in WASAPI shared mode and the pump writes each block to it from
    its own thread. Asked of the driver, which has ``sink_stats`` only where
    a sink can be a speaker.
    """
    mod = driver()
    return (mod is not None and hasattr(mod, "sink_stats")
            and busio() is not None)


def c_sink():
    """True when the pump can write to a C sink from its own thread.

    A USB speaker on the host port publishes one (``c_sink()`` on its
    output). The engine says whether its ``spawn`` takes it, and it needs a
    thread to write from.
    """
    mod = module()
    return bool(mod is not None and getattr(mod, "C_SINK", False)
                and threaded())


class SpeakerWire:
    """The wire `BusioDriver` builds a desktop speaker output on.

    A board's `I2SWire <audiodev.I2SWire>` names pins; a speaker has none,
    so the pin numbers are placeholders the desktop ``I2SOut`` ignores and
    ``sink`` is what picks the device: ``"wasapi"`` is the default speaker,
    and the firmware's README gives the full path syntax.
    """

    port = -1
    sck = 0
    ws = 1
    sd = 2
    mck = None
    mck_fs = None
    sd_in = None

    def __init__(self, sink="wasapi"):
        self.sink = sink

    def __repr__(self):
        return "SpeakerWire(sink=%r)" % (self.sink,)


def duplex():
    """True when this firmware can record while it plays, on one I2S port.

    The driver opens the board's port as a TX/RX channel pair whose RX half
    Python can read (``_audioif.rx_open``), so a speaker and a microphone
    that share a port's clocks -- the ESP32-P4 boards' ES8311 and ES7210, or
    the ES8311's own ADC -- are two halves of one channel rather than two
    owners fighting over it. A board asks this to decide which ``PCMInput``
    to build: `PumpPCMInput` when True, ``machine.I2S`` when not.
    """
    mod = driver()
    return mod is not None and hasattr(mod, "rx_open")


def clock_running():
    """True while the pump's driver has an I2S channel open on this board.

    A board whose codecs need MCLK before I2S exists bootstraps it with PWM
    on the same pin. Starting that PWM while the channel is running takes the
    pin away from it, so both codecs lose their clock mid-stream; a board
    asks this first. False on any firmware that cannot answer.
    """
    mod = driver()
    state = getattr(mod, "i2s_state", None) if mod is not None else None
    if state is None:
        return False
    try:
        return state() is not None
    except Exception:    # noqa: BLE001 - a question must not raise
        return False


def threaded():
    """True where spawn() puts the pull loop on a thread of its own.

    False on WebAssembly, where there is no thread to put it on and
    ``audiopump.service()`` runs the same loop on this one. A build too old to
    answer has a thread, because every build that had the pump before this
    question existed did.
    """
    mod = module()
    if mod is None or not hasattr(mod, "threaded"):
        return True
    return bool(mod.threaded())


def backpressure():
    """True where a full output ring makes the pump wait instead of dropping.

    The one question a desktop driver has to ask before it decides whether to
    park the pump between ticks. With back-pressure the ring *is* the pace --
    exactly as an I2S write is the pace on a board -- so parking is pure cost
    and the pump is left to run. Without it a free-running pump fills the ring
    in milliseconds and loses whole blocks, which is not a glitch you can hear
    past on a recording; it is a hole in the bytes.

    A build too old to answer does **not** have it: every build that had the
    pump before this question existed dropped.
    """
    mod = module()
    if mod is None or not hasattr(mod, "backpressure"):
        return False
    return bool(mod.backpressure())


def now():
    """Frames the pump has pulled since it started, or 0 without one.

    The number an event's frame is compared against, so it is the one to
    schedule from. It is not what a listener has *heard*: subtract whatever
    the sink is holding for that. It wraps every 2^32 frames -- 24.9 hours at
    48 kHz -- and the comparisons inside the queue are wrap-aware, so nothing
    out here has to be.
    """
    mod = module()
    return mod.now() if mod is not None and hasattr(mod, "now") else 0


def events(capacity=96):
    """The pump's event queue, or None on a build with no pump.

    ``audiodev.pump.events()`` is how an app reaches the clock; see
    `Pump.events` for why the queue belongs to the pump and not to the
    app that asked for it.
    """
    return owner().events(capacity)


def ring_bytes(frame_size, chunk_bytes=0, max_block=0):
    """How deep the desktop output ring is, for *frame_size*-byte frames.

    One rule in one place, because three things have to agree on it: the ring
    `RingDriver` allocates, how far ahead of the interpreter a
    free-running pump therefore gets, and how deep anything **feeding** that
    pump has to be -- a `Prefetch`, above all, which the pump would
    otherwise empty between two ticks.

    **This number is the latency of a live event**, and that is why it is two
    drain windows and not eight. A pump the ring paces keeps the ring full, so
    a note pressed now is heard after everything already in it has been handed
    out. Eight chunks is 160 ms at a 20 ms tick, which is a delay you can play
    against a metronome and hear. Two chunks plus a block is 26 ms at a 10 ms
    tick, which is what the parked pump used to give -- the same latency, with
    the pump off the interpreter's timeline instead of on it.

    The floor is two blocks of the graph, because a graph's block is whatever
    its tail offers -- an ``audiocore.RawSample`` offers its entire buffer, so
    a half-second tone is a 96 kB block -- and a ring that cannot hold one is
    the one case back-pressure cannot rescue: it drops, and counts it.
    """
    return max(2 * int(chunk_bytes or 0) + int(max_block or 0),
               2 * int(max_block or 0), 64 * int(frame_size))


def block_size(sample):
    """Bytes in one pull of *sample*, or 0 if it cannot be asked.

    The audiosample protocol publishes ``sample_rate``, ``channel_count`` and
    ``bits_per_sample`` to Python and **not** ``max_buffer_length``, so the one
    number a ring has to be sized against is the one Python cannot see. The
    pump's ``info()`` reads it off the C base struct. Without it a ring is
    sized by guesswork, and an ``audiocore.RawSample`` hands back its whole
    buffer in a single pull -- a half-second tone is a 96 kB block, which a
    64 kB ring silently drops in its entirety.
    """
    mod = module()
    if mod is None or not hasattr(mod, "info"):
        return 0
    try:
        return int(mod.info(sample)[3])
    except Exception:    # noqa: BLE001 - not an audiosample; the caller copes
        return 0


#: How deep we are inside a method that REARRANGES who is sounding, and how
#: many ticks were turned away because of it. A list rather than two globals
#: so the check on the hot path costs no ``global`` statement.
_BUSY = [0, 0]


def rearranging():
    """True while something is rearranging the pump. A tick must not pull.

    **A service tick arrives between bytecodes.** On a board it rides the
    app's shared timer and is delivered by ``micropython.schedule``, so it
    lands wherever it lands -- including halfway through the method that is
    taking one client off the pump and putting another on. The P4 found the
    first instance of this the hard way: a tick inside
    `stop <audiodev.sample_out.AudioOut.stop>` saw a player that read exactly
    like a healthy old-path player, pulled a block, wrote it, and opened
    ``machine.I2S`` on the port the pump had just let go of. Both halves of
    that race were seen on silicon.

    `AudioOut._pumping` closed it for **one player's own** methods. It cannot
    close the rest, because the thing being rearranged is *global*: one pump,
    one graph, one peripheral. A tick that services player B while player A
    is inside `Pump._retarget` reaches the same C module through a
    different Python object, and ``spawn()`` answers the second one with "a
    pump is already spawned".

    So this is the flag, and it is the pump's rather than any player's. It
    nests, because `AudioOut.play` -> `Pump.play` -> `Pump._retarget` is
    three of these deep on one call.
    """
    return _BUSY[0] > 0


def reentered():
    """Ticks turned away because something was rearranging the pump.

    Never a hole: the tick's whole job is to top a buffer up, the buffer is
    hundreds of milliseconds deep, and the next tick does what this one did
    not. A number that climbs says the app's timer is faster than its own
    rearrangement, which is worth knowing and is not worth an exception.
    """
    return _BUSY[1]


def health():
    """The process pump's `Pump.health`, without building one.

    Returns None when this firmware has no pump, so a status screen can ask
    unconditionally.
    """
    if not available():
        return None
    return owner().health()


def _enter():
    _BUSY[0] += 1


def _leave():
    _BUSY[0] -= 1
    if _BUSY[0] < 0:            # a teardown that unwound past the top
        _BUSY[0] = 0


def _turned_away():
    _BUSY[1] += 1


def retarget(mod, sample, loop=False):
    """Swap a live pump's tail, carrying the OUTPUT's loop flag with it.

    The flag belongs to the tail, not to the pump's whole lifetime. A root
    ``audiomixer.Mixer`` replaced by the one client still sounding is a tail
    whose loop is *that client's*, and for as long as ``retarget()`` took one
    argument it kept whatever ``spawn()`` was called with -- so a looping
    client left alone on a **live** pump stopped at the end of its first lap,
    silently, exactly as a mixed one did before ``_tail()`` learned ``loop=``.

    An engine too old for the keyword still swaps the graph; it just cannot
    carry the flag, which is the bug, so say nothing and let the caller's own
    gate report it rather than losing the audio.
    """
    try:
        mod.retarget(sample, loop=loop)
    except TypeError:
        mod.retarget(sample)


def pumpable(sample):
    """True when the pump can pull *sample* itself.

    A file-backed source cannot: its ``get_buffer`` re-enters the interpreter
    to read the VFS, and the pump thread has no interpreter on it. Those go
    through a `Prefetch` into a ring instead.

    This catches the source at the *tail* only. A ``WaveFile`` buried deep in
    a graph is caught by the pump at the first block instead, as a fault --
    the audiosample protocol gives no way to walk backwards. That is a known
    hole, not an oversight.
    """
    return type(sample).__name__ not in FILE_BACKED


class Prefetch:
    """Make a file-backed sample playable on the pump.

    ``WaveFile``, ``MP3Decoder``, ``VorbisDecoder`` and anything else that
    reads through the VFS re-enter the interpreter inside ``get_buffer``, so
    the pump refuses them.
    The interpreter thread reads their PCM into an ``audiopump.Ring`` the
    pump treats as an ordinary source node. The ring takes signed 16-bit
    PCM. Signed and unsigned 8-bit and 16-bit sources keep their sample
    rate and channel count. ``wrote`` counts converted bytes without padding.

    Call `service` from the tick that services the player.
    """

    _use_worker = False

    def __init__(self, sample, *, frames=256, capacity=6, loop=False,
                 min_bytes=0):
        mod = module()
        if mod is None or not hasattr(mod, "Ring"):
            raise RuntimeError("this firmware has no audiopump.Ring")
        self.sample = sample
        self.loop = bool(loop)
        self._feeding = False      # see service(): a tick lands inside it
        self._decode_file = None
        if self._use_worker and hasattr(mod, "Decode") and type(sample).__name__ == "VorbisDecoder":
            file = getattr(sample, "file", None)
            if all(hasattr(file, name) for name in ("readinto", "seek", "tell")):
                seekable = getattr(file, "seekable", None)
                if seekable is None or seekable():
                    offset = file.tell()
                    file.seek(0)
                    try:
                        try:
                            worker = mod.Decode(file, codec="vorbis", loop=self.loop, ahead=64 * 1024)
                        except ValueError:
                            # A valid decoder can have headers larger than the worker's input buffer.
                            worker = None
                        if worker is not None and worker.sample_rate == sample.sample_rate:
                            self.ring = worker
                            self._decode_file = (file, offset)
                            self.block = 1024   # the worker's fixed PCM block size
                            return
                        # The worker plays at the header rate. Keep a decoder's
                        # rate override by feeding its PCM into a Ring instead.
                        if worker is not None:
                            worker.deinit()
                    finally:
                        if self._decode_file is None:
                            file.seek(offset)
        try:
            from audioutility import GET_BUFFER_DONE as done, GET_BUFFER_MORE_DATA as more
            import audioutility as reader
        except ImportError:
            import audiocore as reader
            done, more = GET_BUFFER_DONE, GET_BUFFER_MORE_DATA
        self._get_buffer = reader.get_buffer
        self._reset_buffer = reader.reset_buffer
        self._bits = sample.bits_per_sample
        if self._bits not in (8, 16):
            raise ValueError("Prefetch needs 8-bit or 16-bit PCM")
        if hasattr(reader, "get_structure"):
            signed = reader.get_structure(sample)[1]
        else:
            signed = getattr(sample, "samples_signed", None)
        if signed is None:
            raise ValueError("Prefetch needs to know whether the PCM is signed")
        self._done_status = done
        self._more_status = more
        self.done = False
        # A starved ring emits silence and holds the real frames. Count
        # only the signed 16-bit bytes accepted, excluding final padding.
        self.wrote = 0
        self._held = None          # signed 16-bit PCM not yet accepted
        self._unit = 1             # bytes per element of the held view
        self._at = 0
        # The ring has to outlast one of the player's drain windows. Nothing
        # tops it up while the interpreter is inside produce(), so a ring
        # shallower than that window is emptied by the pump every tick and
        # the underrun rule quietly pastes a block of silence into the file.
        self._frame = sample.channel_count * 2
        block = int(frames) * self._frame
        self.block = block
        # Convert one ring block at a time, even for a much larger source.
        # Keep both positions when a read or a write stops partway through.
        self._converted = None if self._bits == 16 and signed else bytearray(block)
        self._sign_bit = 0 if signed else 128
        self._filled = 0
        self._source = None
        self._offset = 0
        if min_bytes:
            need = (int(min_bytes) + block - 1) // block
            capacity = max(int(capacity), 2 * need)
        self.ring = mod.Ring(
            sample_rate=sample.sample_rate,
            channel_count=sample.channel_count,
            frames=frames,
            capacity=int(capacity),
        )
        # The most one service() call writes: one ring's worth. Without a
        # bound, a source that decodes slower than the pump drains (an MP3
        # decoder short of CPU) never fills the ring, so the call never
        # returned and the app's own tick stopped with it.
        self._room = int(capacity) * block
        self._reset_buffer(sample)

    def service(self, limit=None):
        """Top the ring up and return the bytes moved.

        On the worker path, this calls `Decode.feed` once and returns compressed
        bytes read. The worker sizes its own refill, independently of ``limit``.

        **Not re-entrant, and a tick can land inside it.** The block pulled
        from the file lives in ``self._held`` until the ring has taken all of
        it; a second call arriving in the middle pulls the NEXT block over the
        top of it and the frames in between are gone -- a gap in the file that
        nothing counts, because ``wrote`` is only told about what reached the
        ring. A tick that finds this busy does nothing and the next one tops
        the ring up instead; the ring is deeper than a tick by construction.

        It always comes back: when the ring is full, when the source has
        nothing ready (a stream waiting on the network), or after one ring's
        worth of bytes if *limit* is not given, so a source slower than real
        time can't hold the caller here.
        """
        if self._feeding:
            return 0
        self._feeding = True
        try:
            if self._decode_file is not None:
                return self.ring.feed()
            return self._service(limit)
        finally:
            self._feeding = False

    def _decode_stats(self):
        stats = self.ring.stats()
        if stats[7]:
            raise OSError("Vorbis decode failed (%d)" % stats[7])
        return stats

    def __getattr__(self, name):
        # On the worker path these counters live in the native sample.
        if self._decode_file is not None:
            if name == "done":
                return self._decode_stats()[4] >= 2  # ending or done
            if name == "wrote":
                return self._decode_stats()[0]
        raise AttributeError(name)

    def _read(self):
        if self.done:
            return None
        rewound_empty = False
        while True:
            result, buf = self._get_buffer(self.sample)
            if self.loop and result == self._done_status:
                self._reset_buffer(self.sample)
                if not buf and not rewound_empty:
                    rewound_empty = True
                    continue
            elif result != self._more_status:
                self.done = True
            return buf

    def _convert(self):
        """Fill a reusable signed 16-bit block, carrying short reads across ticks."""
        dst = self._converted
        pos = self._filled
        size = self.block
        while pos < size:
            src = self._source
            if src is None:
                src = self._read()
                if not src:
                    if self.done and pos:
                        self._filled = 0
                        return memoryview(dst)[:pos]
                    self._filled = pos
                    return None
                self._source = src
                self._offset = 0
            at = self._offset
            end = len(src)
            # Flipping the sign bit subtracts the unsigned midpoint.
            # For 8-bit PCM the source becomes the high byte of each short.
            if self._bits == 8:
                mask = self._sign_bit
                while at < end and pos < size:
                    dst[pos] = 0
                    dst[pos + 1] = (src[at] & 255) ^ mask
                    pos += 2
                    at += 1
            elif getattr(src, "itemsize", 1) == 2:
                # Older readers return a view of unsigned shorts.
                while at < end and pos < size:
                    value = src[at]
                    dst[pos] = value & 255
                    dst[pos + 1] = (value >> 8) ^ 128
                    pos += 2
                    at += 1
            else:
                while at < end and pos < size:
                    dst[pos] = src[at] ^ (128 if pos & 1 else 0)
                    pos += 1
                    at += 1
            if at == end:
                self._source = None
            else:
                self._offset = at
        self._filled = 0
        return dst

    def _service(self, limit=None):
        if limit is None:
            limit = self._room
        wrote = 0
        # A write to a full ring counts as an overrun. Leave the next
        # block in the source until the pump has made room.
        while self.ring.level() < self._room:
            if self._held is None or len(self._held) * self._unit - self._at < self._frame:
                buf = self._read() if self._converted is None else self._convert()
                if not buf:
                    if self.done:
                        return wrote + self._flush_tail()
                    return wrote       # a stream waiting for data or an empty loop
                # A short read can leave part of a ring frame. Join it
                # to the next read before offering it to the ring again.
                if self._held is not None:
                    buf = memoryview(bytes(self._held[self._at // self._unit:]) + bytes(buf))
                self._held = buf
                self._unit = getattr(buf, "itemsize", 1)
                self._at = 0
                if len(buf) * self._unit < self._frame:
                    continue
            view = self._held if not self._at else self._held[self._at // self._unit:]
            took = self.ring.write(view)
            self._at += took
            wrote += took
            self.wrote += took
            if self._at >= len(self._held) * self._unit:
                self._held = None
                self._at = 0
            if took == 0 or wrote >= limit:
                break
        return wrote

    def _flush_tail(self):
        """Pad the last partial block so the file's final frames come out.

        The ring hands the pump whole blocks and holds anything shorter -- an
        underrun is a block of silence and the real frames stay put. At the end
        of a file that is a trap: a WAV whose length is not a whole number of
        blocks leaves its last frames in the ring for ever and the player gets
        silence in their place. A 1.0 s file lost its final 512 bytes that way
        and a 0.4 s one did not, which is exactly the shape of bug that ships.
        """
        level = self.ring.level()
        if level == self._room:
            return 0
        short = level % self.block
        remaining = len(self._held) * self._unit - self._at if self._held is not None else 0
        if not short and not remaining:
            return 0
        tail = bytearray(self.block - short)
        if remaining:
            tail[:remaining] = bytes(self._held[self._at // self._unit:])
        took = self.ring.write(tail)
        self.wrote += min(took, remaining)
        if took >= remaining:
            self._held = None
        else:
            self._at += took
        return took

    def fed(self):
        """True when the ring has accepted all the sample's converted PCM.

        Not the same as `done`, which only says the file has been read
        to the end: a block the ring had no room for is still held here, and
        ``wrote`` has not counted it yet. Treating the two as one ended the
        WAV 22 kB early, which is a clean fade-out and looks like nothing.
        """
        if self._decode_file is not None:
            return self._decode_stats()[4] == 3  # done, including PCM tail padding
        return self.done and self._held is None and self._source is None

    def finished(self):
        """True when the file has been read out *and* the ring has drained."""
        if self._decode_file is not None:
            stats = self._decode_stats()
            return stats[4] == 3 and stats[5] == 0
        return self.fed() and self.ring.level() == 0

    def deinit(self):
        ring = self.ring
        if self._decode_file is not None:
            ring.deinit()
            file, offset = self._decode_file
            self._decode_file = None
            self.ring = None
            file.seek(offset)
            return
        self.ring = None
        if ring is not None:
            ring.deinit()


class _WorkerPrefetch(Prefetch):
    """Prefer native Vorbis decoding for a seekable file playing at its own rate."""

    _use_worker = True


class _Driver:
    """Where the pump's blocks go. Subclassed per port.

    Four verbs, because `Pump` rearranges a live output and each port
    answers differently: `spawn` starts one, `retarget` swaps the
    tail *without a gap*, `halt` gives the pump back and `close`
    gives the peripheral back. The desktop drivers below drive the engine
    directly; the board's drives ``I2SOut``, which owns the
    engine on its side of the line.
    """

    needs_service = True

    def spawn(self, sample, status, loop=False):
        raise NotImplementedError

    def retarget(self, sample, loop=False):
        """Point a running pump at *sample*. No gap, no re-open."""
        retarget(module(), sample, loop)

    def halt(self):
        """Stop the pump. The peripheral, if any, stays open."""
        module().shutdown()

    def pause(self):
        """Hold the pump at a block boundary: everything playing is paused."""
        module().park(200000)

    def resume(self):
        """Let a held pump carry on."""
        module().unpark()

    def status(self):
        """The status block the loop writes, or None to use the caller's."""
        return None

    def produce(self, into):
        """Fill *into* with what the pump has made. Returns bytes."""
        return 0

    def opened(self):
        return True

    def close(self):
        pass


class RingDriver(_Driver):
    """Desktop: the pump fills a RAM ring, the interpreter drains it.

    **The ring is the pace.** There is no DMA on a desktop to block the pump,
    so the ring does it: when it has no room for another block the pump thread
    *sleeps*, and this driver's next drain wakes it. Nothing is dropped,
    ``STATUS_RING_OVF`` is 0 by construction, and the pump runs freely between
    ticks -- which is where the DSP finally leaves the app's timeline.

    It did not always. Until back-pressure landed the C ring dropped whole
    blocks rather than overwriting what had not been taken, so this driver had
    to unpark the pump only *inside* produce() and park it again before
    returning. That kept the bytes exact and cost the whole point of a thread:
    a parked pump is a pump the interpreter waits for, and 96 % of the pump
    path's time was inside produce(), waiting. Letting it free-run instead was
    tried, with a policy that stopped the moment the ring reported a drop --
    an app doing 3.5 ms of its own work per tick went from 1811 ms to 1028 ms,
    **1.8x** -- and the audio lost 71 to 5657 blocks every time. That policy
    cannot work: by the time the counter says a block was dropped, the block is
    gone. Making the ring *wait* is the same win with no byte at risk.

    The park path is still here, and it is not dead code: it is what a build
    whose driver has no wait hook gets, and `backpressure` is the
    question that chooses between them. **Latency is the ring**: with
    back-pressure the pump keeps it full, so what is between a live event and
    the speaker is the ring's own depth plus whatever the host transport holds.
    `ahead_ms` says what this one's is.
    """

    def __init__(self, frame_size, *, chunk_bytes=0, max_block=0):
        # The floor is one block of the graph, and a graph's block is whatever
        # its tail offers: an audiocore.RawSample hands back its ENTIRE buffer
        # in one call, so a half-second tone is a 96 kB "block". A ring shorter
        # than that can never hold one -- and a ring that can never hold one
        # cannot be waited on, so the C side drops it and counts it, which is
        # the one case where STATUS_RING_OVF still moves. Four blocks, or four
        # drains, whichever is larger.
        self._ring = bytearray(ring_bytes(frame_size, chunk_bytes, max_block))
        self._frame_size = int(frame_size) or 1
        self._parked = False
        self._status = None
        # Decided once, at spawn: the pump either paces itself or has to be
        # parked, and it cannot change under a running graph.
        self._paced_by_ring = False

    def ahead_ms(self, rate=48000):
        """How much audio the ring holds when full, in milliseconds.

        The bound on a live event's latency through this driver, and the one
        number to state rather than discover: with back-pressure the pump keeps
        the ring full, so a note pressed now is heard after what is already in
        it has been handed out.
        """
        frames = len(self._ring) // self._frame_size
        return frames * 1000.0 / float(rate or 48000)

    def spawn(self, sample, status, loop=False):
        mod = module()
        self._status = status
        self._paced_by_ring = backpressure()
        mod.spawn(sample, _BLOCKS_FOREVER, status, ring=self._ring,
                  loop=loop, timeout_ms=200)
        if self._paced_by_ring:
            # Nothing to park. The pump runs until the ring is full and then
            # sleeps in the C loop, so it is already doing the only thing this
            # driver ever wanted it to do. spawn() sets the engine's "a pump is
            # live" flag on THIS thread before it returns, so running() is
            # already True and the first produce() cannot mistake a pump that
            # has not finished its first block for a dead one.
            #
            # What running() CAN report here is a pump that has already
            # finished, and a short sample under load does that before the
            # interpreter gets its next slice. Asking it as a bare boolean
            # read that as "would not start" and threw away a pump that had
            # just done the whole job (omnipython#52), so ask the status.
            self._parked = False
            if not mod.running():
                # It did not fail to start. It started, and it has already
                # FINISHED -- so ask the status, not the clock. "The pump
                # would not start" was the wrong sentence and sent three
                # sessions looking at thread creation (omnipython#52).
                why = _why_not_running(mod, status)
                if why is None:
                    # The pump pulled the whole graph before this thread was
                    # scheduled again. Its bytes are in the ring and the only
                    # thing left to do is drain them, so this IS a successful
                    # start: tearing it down here threw away a pump that had
                    # done the entire job, 1 to 2 rounds in 100 under contention.
                    #
                    # Accepting it was tried once before and cost a round's
                    # audio 2 or 3 times in ten runs. That loss was never
                    # this branch: it is `AudioOut._next_block` calling a
                    # sample finished on a ring it has not drained, which is
                    # fixed there and which this branch merely makes more
                    # likely to be reached.
                    return
                mod.shutdown()
                raise StartFailed(why)
            return
        # No back-pressure on this build: the pump would free-run and drop, so
        # it runs only inside produce(). park() returns True once the thread is
        # at a block boundary, which is also the handshake that says it
        # STARTED -- a produce() that arrived first used to read running() as
        # False and conclude the pump was dead, one silent round in a hundred
        # play-stop cycles.
        if not mod.park(200000):
            mod.shutdown()
            raise StartFailed("the pump would not start")
        self._parked = True

    def dropped(self):
        """Blocks the ring had no room for. Must be 0; it is the byte stream."""
        status = self._status
        if status is None:
            return 0
        return struct.unpack_from("<Q", status, 10 * 8)[0]

    def waited(self):
        """(times, microseconds) the pump waited for this driver to drain.

        Zero on a build with no back-pressure, and zero on one whose consumer
        is always slower than the ring is deep. It is the number that says the
        ring really is the pace: a pump that never waits is a pump nothing is
        holding back, and on a desktop that means it was dropping.
        """
        status = self._status
        if status is None or len(status) < 34 * 8:
            return (0, 0)
        return struct.unpack_from("<QQ", status, 32 * 8)

    def produce(self, into):
        mod = module()
        if not self._paced_by_ring:
            mod.unpark()
            self._parked = False
        view = memoryview(into)
        at = 0
        idle = 0
        started = None
        while at < len(view):
            # running() is read BEFORE the drain, and that ordering is the
            # whole of the fix: read it after, and a pump that finishes its
            # last block between the two says "stopped" while the block it
            # just wrote is still in the ring. The player then sees an empty
            # ring plus a stopped pump, calls it the end of the sample and
            # throws the block away. Two or three play() calls in a hundred
            # were silent, and nothing in the status block said why.
            live = mod.running()
            got = mod.drain(view[at:])
            if got:
                at += got
                idle = 0
                continue
            if at or not live:
                break
            # Nothing yet and nothing pulled: the pump has been unparked for
            # microseconds and has not finished its first block. Waiting here
            # beats returning a service call that produced nothing -- but not
            # by spinning, which can keep the pump off the very core it needs
            # (omnipython#56; see _FIRST_BLOCK_WAIT_US).
            idle += 1
            if idle <= _FIRST_BLOCK_SPINS:
                continue
            now = _ticks_us()
            if started is None:
                started = now
            elif _ticks_diff(now, started) >= _FIRST_BLOCK_WAIT_US:
                break
            _sleep_us(_FIRST_BLOCK_STEP_US)
        self.rest()
        return at

    def rest(self):
        """Stop the pump running ahead until the next produce().

        A no-op where the ring is the pace: running ahead is exactly what the
        pump is supposed to do there, and it stops on its own when the ring is
        full. Parking it here would put the DSP back on the app's timeline,
        which is the cost this whole change exists to remove.
        """
        if self._paced_by_ring:
            return
        mod = module()
        if not self._parked and mod.running():
            mod.park(200000)
            self._parked = True

    def close(self):
        self._parked = False


class ServiceDriver(RingDriver):
    """WebAssembly and CPython: there is no thread, so this tick *is* the pump.

    Same ring, same drain, same bytes. What changes is where the loop runs:
    ``audiopump.service()`` enters the C pull loop on the interpreter thread
    and returns when the ring is full, so the park/unpark dance above has
    nothing to park -- the pump is at a block boundary whenever Python holds
    the thread, which is always.

    The ring stops being a buffer against a racing thread and becomes the
    **look-ahead**: everything produced in this tick has to last until the
    next one. A tick of T milliseconds therefore needs a ring longer than T,
    and measurably so -- 10 ms wants 4 blocks, 50 ms wants 16 and 200 ms
    wants 64. That is the whole of the difference a missing thread makes;
    the audio is byte-identical either way.
    """

    def __init__(self, frame_size, *, chunk_bytes=0, max_block=0, ahead_ms=0):
        super().__init__(frame_size, chunk_bytes=chunk_bytes,
                         max_block=max_block)
        # A ring that cannot hold what one tick must hand out will starve the
        # sink however fast the machine is, so the look-ahead is sized here
        # rather than discovered in a browser. RingDriver's own floor (four
        # blocks, eight drains) still applies -- this only ever grows it.
        if ahead_ms and frame_size:
            want = int(ahead_ms) * 48 * int(frame_size)
            if max_block:
                want = ((want + max_block - 1) // max_block) * max_block
            if want > len(self._ring):
                self._ring = bytearray(want)

    def spawn(self, sample, status, loop=False):
        mod = module()
        self._status = status
        mod.spawn(sample, _BLOCKS_FOREVER, status, ring=self._ring,
                  loop=loop, timeout_ms=200)
        # No park handshake: spawn() on this port adopts the tail and returns
        # without pulling a block, so there is nothing to wait for and
        # nothing to catch. The first service() below is the first audio.
        self._parked = False

    def produce(self, into):
        mod = module()
        view = memoryview(into)
        at = 0
        while at < len(view):
            # Fill first, then drain -- the opposite order to RingDriver's,
            # and it has to be: nothing else is going to fill it.
            packed = mod.service()
            why = packed & mod.SERVICE_MASK
            live = why != mod.SERVICE_DONE
            got = mod.drain(view[at:])
            if got:
                at += got
                continue
            if at or not live:
                break
            if why == mod.SERVICE_MORE and packed >> mod.SERVICE_SHIFT == 0:
                break
        return at

    def rest(self):
        """Nothing to rest. The pump only runs inside produce()."""


class FixedI2SDriver(_Driver):
    """Play a fixed-format graph with an explicit I2S DMA ring.

    Pass this driver to `Pump.play` for signed 16-bit samples matching
    ``fmt``. The caller powers the codec. The ring holds ``dma_desc``
    descriptors of ``dma_frame`` frames each. ``timeout_ms`` limits how
    long the pump waits on a write. For rate changes, conversion or a
    shared microphone, use `BusioDriver` and its automatic sizing.
    """

    needs_service = False

    def __init__(self, wire, fmt, *, dma_desc, dma_frame, timeout_ms=200):
        self.wire = wire
        self.fmt = fmt
        if dma_desc <= 0 or dma_frame <= 0 or timeout_ms < 0:
            raise ValueError("use a positive DMA ring size and a nonnegative timeout")
        self.dma_desc = dma_desc
        self.dma_frame = dma_frame
        self.timeout_ms = timeout_ms

    def _check(self, sample):
        fmt = self.fmt
        if (fmt.bits != 16 or sample.bits_per_sample != fmt.bits
                or sample.sample_rate != fmt.rate or sample.channel_count != fmt.channels):
            raise ValueError("the sample must match the 16-bit I2S format")

    def retarget(self, sample, loop=False):
        self._check(sample)
        super().retarget(sample, loop)

    def spawn(self, sample, status, loop=False):
        self._check(sample)
        w, fmt = self.wire, self.fmt
        port = driver()
        port.i2s_start(w.port, w.sck, w.ws, w.sd, fmt.rate, bits=16,
                       channels=fmt.channels, mclk=-1 if w.mck is None else w.mck,
                       mclk_fs=w.mck_fs, dma_desc=self.dma_desc, dma_frame=self.dma_frame)
        try:
            module().spawn(sample, _BLOCKS_FOREVER, status, sink=True,
                           loop=loop, timeout_ms=self.timeout_ms)
        except Exception:
            # After a successful spawn, shutdown owns the channel instead.
            port.i2s_stop()
            raise

    def starved(self):
        """Bytes of silence counted by the I2S driver, if it counts them."""
        count = getattr(driver(), "i2s_starved_bytes", None)
        return count() if count is not None else None


class BusioDriver(_Driver):
    """Play through the native I2S or DAC output that owns the pump.

    An I2S wire uses the ``I2SOut`` from `busio`.
    A `DACWire <audiodev.DACWire>` uses the ``AudioOut`` from `dac`.

    This is the default for sample playback. ``I2SOut`` opens the channel, spawns the pump,
    converts anything that is not already signed 16-bit on the pump's thread,
    reads a file through a ring of its own, retunes the bus to the sample's
    rate on every ``play()``, sizes the DMA descriptor **in time** and refuses
    a second output with CircuitPython's own "Peripheral in use". None of that
    is ``audiodev``'s to reimplement, and all of it used to be: this class
    opened the channel with ``_audioif.i2s_start`` and a ``dma_frame=128``
    fixed at every rate, which is the descriptor bug ``audiobusio`` already
    measured and fixed (67 starved blocks in 2 s at 8 kHz; zero at ``rate/200``).

    What stays here is the policy nothing below the line knows about: the
    codec. ``I2SOut`` does not know a codec exists -- CircuitPython's does not
    either -- so the board's ``audio_power`` role is raised here, with the
    volume the transport is holding, and the transport is told its hardware is
    live so ``set_volume()`` and ``mute()`` reach the codec while the pump
    plays. That was measured on the P4 as a volume knob that stored a number
    and reached nothing.

    Two keywords of ``I2SOut``'s are ours rather than CircuitPython's and both
    are used here: ``port=`` (a board can have the codec on one port and a
    microphone on another) and ``main_clock_fs=`` (the board's ``I2SWire``
    has carried it since before this module existed). ``sink=`` is the third,
    and on a desktop it is what makes this class testable at all -- see
    `open`.
    """

    needs_service = False

    def __init__(self, wire, fmt, *, power=None, volume=None, transport=None):
        self.wire = wire
        self.fmt = fmt
        # The transport that published the wire. Nothing opens it on this
        # path, so it has to be told its codec is live or its set_volume()
        # and mute() go nowhere -- see PCMOutput.hardware_live.
        self.transport = transport
        self._power = power
        # `volume=` is where the codec will sit while this plays. Left out, it
        # is whatever the transport is already holding (100 with no transport).
        if volume is None:
            volume = getattr(transport, "volume", 100)
        self.volume = int(volume)
        self.out = None

    def open(self):
        if self.out is not None:
            return
        w = self.wire
        # A DACWire names a left channel; an I2SWire never does.
        on_dac = getattr(w, "left", None) is not None
        mod = dac() if on_dac else busio()
        if mod is None:
            raise RuntimeError("this firmware has no %s" % (
                "audioio.AudioOut" if on_dac else "audiobusio.I2SOut"))
        if self._power is not None:
            # With the volume where the board will take it. Nothing opens the
            # transport on this path, so PCMOutput.open()'s "apply the
            # hardware volume and mute" never runs and the codec would come up
            # at whatever the last thing to touch it left behind.
            try:
                self._power(True, volume=self.volume)
            except TypeError:
                self._power(True)
        if on_dac:
            kwargs = {"right_channel": w.right, "sample_rate": self.fmt.rate}
            ms = getattr(self.transport, "buffer_ms", None)
            if ms:
                kwargs["buffer_ms"] = int(ms)
            try:
                try:
                    self.out = mod.AudioOut(w.left, **kwargs)
                except TypeError:
                    if ("buffer_ms" not in kwargs
                            or mod is _utility_output("AudioOut")):
                        raise
                    # A firmware from before buffer_ms=: its ring is fixed.
                    del kwargs["buffer_ms"]
                    self.out = mod.AudioOut(w.left, **kwargs)
            except Exception:
                if self._power is not None:
                    self._power(False)
                raise
            self._mark_transport(True)
            return
        kwargs = {"sample_rate": self.fmt.rate}
        port = getattr(w, "port", -1)
        if port is not None and int(port) >= 0:
            kwargs["port"] = int(port)
        mck_fs = getattr(w, "mck_fs", None)
        if mck_fs:
            kwargs["main_clock_fs"] = int(mck_fs)
        # A wire that names a file is a DESKTOP wire, and it is the whole of
        # how this class is proved without a board: `audiobusio` on unix is
        # the same object with the same lifecycle, paced off the wall clock,
        # writing where it is told. A board's I2SWire has no `sink` and this
        # never fires.
        sink = getattr(w, "sink", None)
        if sink is not None:
            kwargs["sink"] = sink
        # The microphone's pin, where it shares this port's clocks. The output
        # then opens the port as a TX/RX pair, so a PumpPCMInput opened later
        # joins this channel instead of being refused -- and one opened
        # earlier is joined by this output. Only on a driver that can read the
        # RX half; an older I2SOut has no `data_in` to take.
        sd_in = getattr(w, "sd_in", None)
        if sd_in is not None and duplex():
            kwargs["data_in"] = int(sd_in)
        try:
            self.out = mod.I2SOut(w.sck, w.ws, w.sd, main_clock=w.mck,
                                  **kwargs)
        except Exception:
            # The codec is up and nothing is going to play through it. Put it
            # back rather than leaving a board humming at whatever the rails
            # do with no clock on them.
            if self._power is not None:
                self._power(False)
            raise
        self._mark_transport(True)

    def _mark_transport(self, live):
        t = self.transport
        if t is None:
            return
        if (live and hasattr(t, "set_volume")
                and getattr(t, "volume", None) != self.volume):
            # Going live makes the transport write the volume IT holds to the
            # codec (hardware_live below), after `power(True, volume=...)` has
            # written ours. Two numbers for one register, and the transport's
            # won: a driver built with volume=85 played at the transport's 100
            # (REG32 0xBF, not 0xB0). The driver's number is the one it was
            # asked for, so the transport takes it first.
            t.set_volume(self.volume)
        if hasattr(t, "hardware_live"):
            t.hardware_live(live)

    def opened(self):
        return self.out is not None

    def spawn(self, sample, status, loop=False):
        self.open()
        self.out.play(sample, loop=loop)

    def retarget(self, sample, loop=False):
        # `I2SOut.retarget` rather than `audiopump.retarget` behind its back:
        # the output roots the graph it is playing, so swapping the tail
        # underneath it would leave `I2SOut` holding the OLD one and the new
        # one unrooted while a thread pulls it.
        self.out.retarget(sample, loop=loop)

    def halt(self):
        out = self.out
        if out is not None:
            out.stop()

    def pause(self):
        # The output's own pause, not a park behind its back: `I2SOut` stops
        # counting starved audio before it parks, and the bus clocks the
        # pause's zeros on purpose. Parked from here, the pause's silence was
        # counted as starvation.
        out = self.out
        if out is not None and out.playing and not out.paused:
            out.pause()

    def resume(self):
        out = self.out
        if out is not None and out.paused:
            out.resume()

    def playing(self):
        out = self.out
        return out is not None and out.playing

    def starved(self):
        """Bytes of silence the I2S output clocked while waiting for audio."""
        out = self.out
        return 0 if out is None else out.starved()

    def status(self):
        out = self.out
        return None if out is None else out.status

    @property
    def pump_frame_bytes(self):
        out = self.out
        return 0 if out is None else getattr(out, "pump_frame_bytes", 0)

    def close(self):
        out = self.out
        self.out = None
        self._mark_transport(False)
        if out is not None:
            try:
                out.deinit()      # stops, joins, and gives the channel back
            except Exception:     # noqa: BLE001 - a close must not raise into
                pass              # somebody else's teardown
        if self._power is not None:
            self._power(False)


class SinkDriver(_Driver):
    """The graph goes to an output's C sink, written by the pump's thread.

    For an output that isn't the board's own I2S but can take PCM from
    native code: a USB speaker on the host port. The pump renders the graph
    and writes each block into the speaker's stream itself, so no audio
    waits for the interpreter.

    The output's buffer may be large, for the times the interpreter fills
    it instead. The pump keeps only ``ahead_ms`` of sound queued in it,
    which is the delay this path adds.

    The pump's bytes don't pass through the transport, so where its volume
    and mute are software the pump applies them: `level` hands it the
    transport's current setting. A transport with hardware volume, such as
    a Bluetooth speaker's source, applies its own, and the pump's bytes go
    at full scale.

    Args:
        transport: A ``PCMOutput`` with ``c_sink()`` and ``capacity()``. It
            is kept, so its stream lasts as long as this driver.
        ahead_ms: Sound kept queued in the output. The default is the
            transport's ``c_sink_ahead_ms``, or 10.

    A transport may also name the priority the pump's thread should run at
    while it writes there, as ``c_sink_prio``. A USB speaker does: the task
    that sends its packets must be able to interrupt the pump, or packets go
    missing while a block renders. And it may set ``c_sink_psram`` to put the
    pump's stack in PSRAM, where the board's internal RAM is too short for it.

    An output that plays from a buffer of its own, as a Bluetooth source
    does, may name ``c_sink_lead_ms``: while it still holds more than that,
    the pump waits for the graph's ring to fill again rather than write a
    block of silence when the ring runs dry, so a late decoder costs
    nothing heard. Every other output keeps the silent block, which a
    device clocked by its own wire needs.
    """

    needs_service = False

    def __init__(self, transport, ahead_ms=None):
        self.transport = transport
        if ahead_ms is None:
            ahead_ms = getattr(transport, "c_sink_ahead_ms", 10)
        self.ahead_ms = ahead_ms
        self._status = None

    def _check(self, sample):
        fmt = self.transport.format
        if (sample.sample_rate != fmt.rate or sample.channel_count != fmt.channels
                or sample.bits_per_sample != 16 or fmt.bits != 16):
            raise ValueError(
                "the output is %d Hz, %d channels, %d-bit and the pump writes the "
                "graph as it is: %d Hz, %d channels, %d-bit"
                % (fmt.rate, fmt.channels, fmt.bits, sample.sample_rate,
                   sample.channel_count, sample.bits_per_sample))

    def retarget(self, sample, loop=False):
        self._check(sample)
        retarget(module(), sample, loop)

    def spawn(self, sample, status, loop=False):
        self._check(sample)
        t = self.transport
        fmt = t.format
        blob = t.c_sink()           # opens the stream
        capacity = t.capacity()
        ahead = fmt.rate * self.ahead_ms // 1000 * fmt.frame_size
        block = block_size(sample)
        # Room for a whole block when the pump starts one, and never more
        # asked for than the output can have.
        room = max(block, capacity - ahead)
        if room > capacity:
            raise ValueError("the output's buffer is smaller than one block of the graph")
        self._status = status
        kwargs = {}
        prio = getattr(t, "c_sink_prio", None)
        if prio is not None:
            kwargs["prio"] = prio
        if getattr(t, "c_sink_psram", False):
            kwargs["psram"] = True
        lead_ms = getattr(t, "c_sink_lead_ms", None)
        if lead_ms and getattr(module(), "SINK_LEAD", False):
            kwargs["sink_capacity"] = capacity
            kwargs["sink_lead"] = fmt.rate * lead_ms // 1000 * fmt.frame_size
        module().spawn(sample, _BLOCKS_FOREVER, status, sink=blob, loop=loop,
                       timeout_ms=200, sink_room=room, sink_gain=self._gain(), **kwargs)

    def _gain(self):
        t = self.transport
        if "hardware-volume" in getattr(t, "capabilities", ()):
            # The output applies its own volume and mute, so the pump's bytes
            # go at full scale or the level would be applied twice.
            return 1.0
        return 0.0 if t.muted else t.volume / 100

    def level(self):
        """Take the transport's volume and mute to the playing pump."""
        if self._status is not None:
            module().sink_gain(self._gain())

    starved_unit = "packets"

    def starved(self):
        """Packets the sink padded with silence, if it counts them."""
        count = getattr(self.transport, "c_sink_starved_packets", None)
        return count() if count is not None else None

    def status(self):
        return self._status

    def close(self):
        self._status = None


_TAKES = {"left": 0, "right": 1, "mix": 2}
_OPENERS = {"i2s": "rx_open", "pdm": "pdm_open", "adc": "adc_open"}
_WHAT = {"i2s": "the pump's I2S channel", "pdm": "a PDM microphone",
         "adc": "an analog microphone"}


def _wire_kind(wire):
    """``"pdm"`` for a `PDMWire`, ``"adc"`` for an `AnalogWire`, else ``"i2s"``."""
    if getattr(wire, "clock", None) is not None:
        return "pdm"
    if getattr(wire, "pin", None) is not None:
        return "adc"
    return "i2s"


def _byte_span(buf):
    """A view of ``buf``, its item size and its length in bytes.

    The driver counts bytes, but a view of an ``array("h")`` counts items,
    so the read offset is divided by the item size before slicing.
    """
    view = memoryview(buf)
    size = len(bytes(view[:1])) if len(view) else 1
    return view, size, len(view) * size


class PumpPCMInput(PCMInput):
    """Capture from the RX half of the pump's own I2S channel.

    On a board whose speaker and microphone share one I2S port,
    ``machine.I2S`` can have only one of them: it opens one direction per
    port, and opening the second silently takes the port from the first.
    The pump's driver opens the port as a TX/RX pair instead, and this
    reads the RX half -- so an ``audio_out`` can play while this records,
    in either order, and closing one leaves the other running.

    It is a ``PCMInput`` like any other: ``readinto()`` fills the buffer
    and blocks until it has, ``areadinto()`` waits without blocking the
    loop, and gain and mute are the board's codec. What is different is
    underneath: the driver's interrupt copies every finished DMA block
    into a ring of ``ring_bytes``, so a reader that falls behind by less
    than that loses nothing. ``stats()["dropped"]`` counts the frames a
    slower reader lost.

    The channel is opened (or joined) BEFORE the codec is brought up, so
    the codec's setup runs with the channel's MCLK already on its pin; a
    board must not start a PWM clock on that pin while
    `clock_running` says the channel is up.

    ``take`` picks what a one-channel recording hears from a two-slot
    wire: ``"left"``, ``"right"``, or ``"mix"``, their average, which is
    the right answer for a codec with a microphone in each slot.

    A board with no I2S microphone hands it another wire. On a
    `PDMWire <audiodev.PDMWire>` the firmware decimates a PDM microphone in
    hardware, and on an `AnalogWire <audiodev.AnalogWire>` it samples an
    ADC pin on a timer; both record mono, into the same kind of ring, and
    neither shares a clock with the output, so they record at any rate the
    board declares while anything plays. The Arduino GIGA R1 records this
    way.
    """

    def __init__(self, format, *, wire, ring_bytes=20000, take="mix",
                 timeout_ms=1000, before_open=None, **kwargs):
        super().__init__(format, **kwargs)
        if format.bits != 16 or format.channels not in (1, 2):
            raise ValueError(
                "the pump's I2S capture is signed 16-bit, one or two "
                "channels")
        self._kind = _wire_kind(wire)
        if self._kind == "i2s" and getattr(wire, "sd_in", None) is None:
            raise ValueError("this wire has no microphone pin (sd_in)")
        if self._kind != "i2s" and format.channels != 1:
            raise ValueError("this microphone records one channel")
        if format.channels == 2:
            self._take = 3
        elif take in _TAKES:
            self._take = _TAKES[take]
        else:
            raise ValueError("take must be 'left', 'right' or 'mix'")
        self.wire = wire
        self.ring_bytes = int(ring_bytes)
        self.timeout_ms = int(timeout_ms)
        self._before_open = before_open
        self._held = False

    def open(self):
        if self.is_open:
            return self
        if self._before_open is not None:
            self._before_open()
        mod = driver()
        opener = _OPENERS[self._kind]
        if mod is None or not hasattr(mod, opener):
            raise OSError("this firmware cannot record from %s"
                          % _WHAT[self._kind])
        w = self.wire
        if self._kind == "pdm":
            mod.pdm_open(w.clock, w.data, self.format.rate)
        elif self._kind == "adc":
            mod.adc_open(w.pin, self.format.rate)
        else:
            mod.rx_open(w.port, w.sck, w.ws, w.sd, w.sd_in, self.format.rate,
                        mclk=-1 if w.mck is None else w.mck,
                        mclk_fs=w.mck_fs, ring=self.ring_bytes,
                        take=self._take)
        self._held = True
        try:
            super().open()
        except Exception:
            self._release()
            raise
        return self

    def _release(self):
        if self._held:
            self._held = False
            mod = driver()
            if mod is not None:
                mod.rx_close()

    def _close(self):
        self._release()

    def stats(self):
        """``captured`` and ``dropped`` frames, and ``waiting`` bytes."""
        mod = driver()
        if mod is None or not hasattr(mod, "rx_stats"):
            return {"captured": 0, "dropped": 0, "waiting": 0}
        captured, dropped, waiting = mod.rx_stats()
        return {"captured": captured, "dropped": dropped,
                "waiting": waiting}

    def _read_some(self, view):
        return driver().rx_read(view)

    def _readinto(self, buf):
        view, size, total = _byte_span(buf)
        got = 0
        idle_ms = 0
        while got < total:
            n = self._read_some(view[got // size:])
            if n:
                got += n
                idle_ms = 0
                continue
            # A DMA block lands every 5 ms; anything near the timeout
            # means the channel is not clocking at all.
            if idle_ms >= self.timeout_ms:
                raise OSError("the microphone delivered nothing for %d ms"
                              % self.timeout_ms)
            _sleep_ms(2)
            idle_ms += 2
        return got

    async def _areadinto(self, buf):
        view, size, total = _byte_span(buf)
        got = 0
        idle_ms = 0
        while got < total:
            n = self._read_some(view[got // size:])
            if n:
                got += n
                idle_ms = 0
                continue
            if idle_ms >= self.timeout_ms:
                raise OSError("the microphone delivered nothing for %d ms"
                              % self.timeout_ms)
            await _async_sleep_ms(5)
            idle_ms += 5
        return got



def pcm_input(format, **kwargs):
    """Build a `PumpPCMInput` (see its docstring for the keywords)."""
    return PumpPCMInput(format, **kwargs)


class PumpOutput:
    """A push stream on the pump: ``PCMOutput``'s ``_write``, over a Ring.

    On **esp32** this is what a ``PCMOutput`` has to become, because the pump
    owns the I2S channel and ``machine.I2S`` cannot be opened beside it. The
    contract lines up exactly: ``audiopump.Ring.write()`` takes whole frames
    and returns bytes accepted, which is ``try_write()``'s, and ``space()`` is
    bytes, which is what the fill-to-space rule counts in.

    On a **desktop host it is not used, and that is the answer rather than an
    omission**: the transport there is already a push queue with its own
    thread behind it, so putting the pump in the middle would copy every byte
    into a ring and out again to reach the same queue, for nothing. The pump
    earns its place where it owns the peripheral or pulls a graph.

    Mix it into audiodev with::

        class MyOut(PCMOutput):
            def _write(self, buf):  return self._ring.write(buf)
            def space(self):        return self._ring.space()

    which is what `attach_stream` builds.
    """

    def __init__(self, fmt, *, frames=256, capacity=6):
        mod = module()
        if mod is None or not hasattr(mod, "Ring"):
            raise RuntimeError("this firmware has no audiopump.Ring")
        self.format = fmt
        self.ring = mod.Ring(sample_rate=fmt.rate, channel_count=fmt.channels,
                             frames=frames, capacity=capacity)

    # A tick can land between `deinit()`'s first two lines, and an app whose
    # tick writes PCM would then find `self.ring` None and get an
    # AttributeError out of its own timer callback. A stream that has been
    # closed accepts nothing and holds nothing, which is what a caller can
    # act on; raising out of somebody's teardown is not.
    def write(self, buf):
        ring = self.ring
        return 0 if ring is None else ring.write(buf)

    def space(self):
        ring = self.ring
        return 0 if ring is None else ring.space()

    def level(self):
        ring = self.ring
        return 0 if ring is None else ring.level()

    def drain(self):
        """Nothing to do: the pump is the consumer and it never blocks."""
        return None

    def deinit(self):
        # Off the pump FIRST. A deinited Ring left registered as a client is
        # rebuilt into the next root Mixer, and audiomixer raises on it -- from
        # inside an unrelated player's close().
        _enter()
        try:
            ring = self.ring
            self.ring = None
            owner().stop(self)
        finally:
            _leave()
        if ring is not None:
            ring.deinit()


def attach_stream(fmt, *, driver=None, frames=256, capacity=6):
    """Put a push stream on the pump beside whatever else is sounding.

    Returns a `PumpOutput` the caller writes PCM into, already
    registered as a pump client -- so an ``AudioOut`` graph and this stream
    are summed by a root Mixer and come out of one peripheral.

    This caller DID ask for the pump, so it plays with ``raises=True`` and a
    refusal arrives as the driver's own exception -- the ``ValueError`` that
    says whether it was the rate or the sample width -- rather than as a
    ``RuntimeError`` carrying a copy of its wording.
    """
    stream = PumpOutput(fmt, frames=frames, capacity=capacity)
    _enter()
    try:
        took = owner().play(stream, stream.ring, driver=driver, raises=True)
    except Exception:
        _leave()
        stream.deinit()
        raise
    else:
        _leave()
    if not took:
        stream.deinit()
        raise RuntimeError(owner().fault() or "the pump would not take it")
    return stream


class PumpPCMOutput(PCMOutput):
    """A `PCMOutput` that writes into the pump, for a board whose pump owns
    the only output there is.

    A DAC board has no ``machine.I2S`` to open beside the pump, so its
    ``pcm_out`` is this: opening it puts a ring on the pump with
    `attach_stream`, and ``write()`` fills the ring. A sample graph playing
    at the same time is summed with it. The ring takes what it has room
    for and returns 0 when full, so wrap it in `pace_output
    <audiodev.pace_output>` the way an I2S board wraps ``machine.I2S``.

    ``wire`` is published for `AudioOut <audiodev.sample_out.AudioOut>`,
    which finds it on its transport and plays a graph straight through
    `BusioDriver` without opening this stream at all.
    """

    def __init__(self, format, *, wire, audio_power=None, frames=256,
                 capacity=6, buffer_ms=None):
        super().__init__(format)
        self.wire = wire
        #: The audio the DAC's own ring should hold, in milliseconds, or None
        #: for the firmware's default. `BusioDriver` hands it to
        #: ``AudioOut(buffer_ms=)``.
        self.buffer_ms = buffer_ms
        self.audio_power = audio_power
        self._frames = frames
        self._capacity = capacity
        self._stream = None

    def _open(self):
        driver = BusioDriver(self.wire, self.format, power=self.audio_power,
                             transport=self)
        self._stream = attach_stream(self.format, driver=driver,
                                     frames=self._frames,
                                     capacity=self._capacity)

    def _close(self):
        stream = self._stream
        self._stream = None
        if stream is not None:
            stream.deinit()

    def _write(self, buf):
        stream = self._stream
        return 0 if stream is None else stream.write(buf)

    def space(self):
        stream = self._stream
        return 0 if stream is None else stream.space()

    def queued_size(self):
        stream = self._stream
        return 0 if stream is None else stream.level()

    def is_active(self):
        return self.queued_size() > 0


def _output_of(driver):
    """What a driver writes to when it isn't the board's own output."""
    return driver.transport if isinstance(driver, SinkDriver) else None


class _Client:
    """One thing sounding through the pump, and whether it is paused."""

    __slots__ = ("owner", "sample", "paused", "loop")

    def __init__(self, owner, sample, loop=False):
        self.owner = owner
        self.sample = sample
        self.paused = False
        # Whose loop this is. A RawSample has no idea it is being looped --
        # CircuitPython puts the flag on the OUTPUT, and so does the pump --
        # so the client has to carry it or a looping sample plays one buffer
        # and stops. Which is exactly what a second client used to do to the
        # first: every mixer voice was hardcoded loop=False.
        self.loop = bool(loop)


class Pump:
    """The one pump, and who is sounding through it.

    Clients come and go with `play` and `stop`. One client is the
    pump's tail directly. A second client makes a root ``audiomixer.Mixer``
    with a voice each, at level 1.0 -- the Mixer *sums*, so two loud clients
    clip, which is the same arithmetic two CircuitPython ``AudioOut``\\ s into
    one DAC would do and is stated rather than quietly halved. The old root is
    retired one generation late, never deinited straight after the retarget:
    doing that immediately is a race the P4 caught, with fault=deinited.
    """

    def __init__(self):
        mod = module()
        self._status = bytearray(mod.STATUS_BYTES) if mod else bytearray(0)
        self._skipped_frames = 0
        self._clients = []
        self._driver = None
        self._root = None
        self._retired = None
        self._spawned = False
        self._fault = None
        # The sentence is what happened; this is whether it is still in the
        # way. They came apart because a fault that had already been torn
        # down went on refusing every later `play()` for the rest of the
        # boot, silently, and the speaker came back on `machine.I2S`
        # (omnipython#45). A pump with no clients, no thread and no driver has
        # nothing broken left to carry, so `_shutdown` clears this and keeps
        # the sentence for whoever wants to report it.
        self._blocked = False
        self._refusal = None
        self._events = None

    # --- the clock -------------------------------------------------------

    def events(self, capacity=96):
        """The pump's event queue, or None on a build without a pump.

        One queue, for the same reason there is one pump: it is the pump that
        applies it, at the top of each block, on its own thread. An app puts
        notes on it with a frame number -- see ``Instrument.scheduled()`` in
        audioinstruments -- and the groove then stops caring what the
        interpreter thread is doing.

        **It is re-attached here rather than by the app**, because
        ``audiopump.shutdown()`` drops the queue along with the thread, and a
        player calling ``play()`` a second time goes through a shutdown.
        An app that attached its own queue once would find it quietly stopped
        being applied on the next kit change, with no error anywhere. It is
        also emptied at that point: every frame in it was stamped against a
        clock that has just gone back to zero.
        """
        mod = module()
        if mod is None or not hasattr(mod, "Events"):
            return None
        if self._events is None:
            self._events = mod.Events(capacity=capacity)
            self._attach_events()
        return self._events

    def _attach_events(self):
        """Hand the queue to the pump. Safe before spawn and after one."""
        mod = module()
        if mod is None or self._events is None:
            return
        try:
            self._events.clear()
            mod.events(self._events)
        except Exception as exc:  # noqa: BLE001 - audio can continue without the queue
            boarddev.log("audiodev.pump", "Attaching the audio pump event queue failed.", exc, quiet=True)

    # --- clients ---------------------------------------------------------

    def _find(self, owner):
        for client in self._clients:
            if client.owner is owner:
                return client
        return None

    def clients(self):
        return len(self._clients)

    def format(self):
        """``(rate, channels)`` of the live mix, or None when nothing plays.

        The pump mixes every client at the first client's format, so this is
        what a tap of the mix carries.
        """
        if not self._clients:
            return None
        sample = self._clients[0].sample
        return (sample.sample_rate, sample.channel_count)

    def play(self, owner, sample, driver=None, loop=False, raises=False):
        """Put *owner*'s *sample* on the pump. Returns True when it sounds.

        A refusal returns ``False`` and leaves the reason on `fault`.
        `AudioOut` raises `audiodev.AudioPumpError` with that reason.

        Pass ``raises=True`` to catch the driver's own exception. For example,
        ``I2SOut.retarget`` raises ``ValueError`` for a rate change or
        a sample that is not signed 16-bit. Callers that take the ``False``
        can inspect that exception with `refusal`.
        """
        _enter()
        try:
            return self._play(owner, sample, driver, loop, raises)
        finally:
            _leave()

    def _play(self, owner, sample, driver, loop, raises=False):
        if self._blocked:
            return False
        # A different output would silently ignore the requested DMA ring.
        if (self._clients and driver is not self._driver
                and (isinstance(driver, FixedI2SDriver)
                     or isinstance(self._driver, FixedI2SDriver))):
            self._fault = "the pump is playing to another output"
            return False
        held = self.paused()
        client = self._find(owner)
        if client is None:
            client = _Client(owner, sample, loop=loop)
            self._clients.append(client)
        else:
            client.sample = sample
            client.paused = False
            client.loop = bool(loop)
        if self._driver is None:
            self._driver = driver
        elif driver is not None and _output_of(driver) is not _output_of(self._driver):
            # There is one pump and it is writing to another output. Mixing
            # this client in would play it there.
            self._clients.remove(client)
            self._fault = "the pump is playing to another output"
            return False
        try:
            self._retarget()
        except Exception as exc:          # noqa: BLE001 - reported, not raised
            self._clients.remove(client)
            self._note(exc)
            if not self._clients:
                # Nothing is sounding, so there is nothing half-swapped to
                # protect: tear the pump down, which is also what clears the
                # block. The next play() gets a fresh driver and a fresh
                # channel rather than a refusal it cannot see.
                #
                # Guarded, because a teardown that raises here would replace
                # the refusal the caller actually needs to see with whatever
                # went wrong on the way out -- and under `raises=True` that is
                # the exception they would get.
                try:
                    self._shutdown()
                except Exception:    # noqa: BLE001 - the refusal outranks it
                    pass
            if raises:
                raise
            return False
        if held:
            # Everything was paused, so the pump is held: this client would
            # be retargeted in and never heard.
            self._settle()
        return True

    def stop(self, owner):
        _enter()
        try:
            self._stop(owner)
        finally:
            _leave()

    def _stop(self, owner):
        client = self._find(owner)
        if client is None:
            return
        held = self.paused()
        self._clients.remove(client)
        if not self._clients:
            self.shutdown()
            return
        try:
            self._retarget()
        except Exception as exc:    # noqa: BLE001 - a client leaving must not
            # take the others' audio out with it, and it must not raise inside
            # somebody else's close().
            self._note(exc)
            self.shutdown()
            return
        if held != self.paused():
            # The last client still playing has gone and the rest are paused:
            # hold the pump, or they play on.
            self._settle()

    def pause(self, owner):
        _enter()
        try:
            client = self._find(owner)
            if client is not None:
                client.paused = True
            self._settle()
        finally:
            _leave()

    def resume(self, owner):
        _enter()
        try:
            client = self._find(owner)
            if client is not None:
                client.paused = False
            self._settle()
        finally:
            _leave()

    def paused(self):
        return bool(self._clients) and all(c.paused for c in self._clients)

    def _settle(self):
        """Hold the pump while everything is paused; let it go when
        something is not. The driver does it, because a board's output has a
        pause of its own that must know it is a pause."""
        mod = module()
        if mod is None or not self._spawned:
            return
        driver = self._driver
        if self.paused():
            if driver is None:
                mod.park(200000)
            else:
                driver.pause()
        elif driver is None:
            mod.unpark()
        else:
            driver.resume()

    # --- the graph -------------------------------------------------------

    def _tail(self):
        if len(self._clients) == 1:
            return self._clients[0].sample
        import audiomixer

        first = self._clients[0].sample
        # Firmware and MicroPython wasm have always mixed in 2048 bytes.
        # The wheel uses two source blocks when the sample reports a length.
        buffer_size = 2048
        if sys.implementation.name == "cpython":
            import audiocore

            length = audiocore.get_structure(first)[2]
            if length:
                buffer_size = length * 2
        mixer = audiomixer.Mixer(
            voice_count=len(self._clients),
            sample_rate=first.sample_rate,
            channel_count=first.channel_count,
            bits_per_sample=first.bits_per_sample,
            samples_signed=True,
            buffer_size=buffer_size,
        )
        for voice, client in enumerate(self._clients):
            mixer.voice[voice].level = 1.0
            mixer.play(client.sample, voice=voice, loop=client.loop)
        return mixer

    def _retarget(self):
        mod = module()
        old_root = self._root
        tail = self._tail()
        self._root = tail if tail is not self._clients[0].sample else None
        # One client IS the tail, so its loop is the pump's; a Mixer never
        # says DONE, so a mixer tail never wants one and each voice carries
        # its own instead.
        loop = self._root is None and self._clients[0].loop
        if self._spawned and mod.running():
            # The LIVE branch: a client arriving at, or leaving, a pump that
            # is still sounding. No gap, no re-open, and on a board no codec
            # power cycle -- which is the whole reason a kit change does not
            # click. `loop` travels with the tail; for as long as it did not,
            # a looping client left alone here stopped at the end of its lap.
            if self._driver is not None:
                self._driver.retarget(tail, loop=loop)
            else:
                retarget(mod, tail, loop)
            self._release_retired()
            self._retired = old_root
            return
        if self._spawned:
            # A pump that stopped by itself still holds its task and its I2S
            # channel, and spawn() refuses it with "a pump is already spawned".
            # Between the laps of a looping sample that window is wide open,
            # and a second client arriving in it hit exactly that.
            if self._driver is not None:
                self._driver.halt()
            else:
                mod.shutdown()
            self._spawned = False
        self._release_retired()
        self._retired = old_root
        self._skipped_frames = 0
        for i in range(len(self._status)):
            self._status[i] = 0
        if self._driver is not None:
            self._driver.spawn(tail, self._status, loop=loop)
        else:
            mod.spawn(tail, _BLOCKS_FOREVER, self._status, loop=loop,
                      timeout_ms=200)
        self._spawned = True
        # The teardown above took the queue with it. See Pump.events().
        self._attach_events()

    def _release_retired(self):
        retired = self._retired
        self._retired = None
        if retired is None:
            return
        deinit = getattr(retired, "deinit", None)
        if deinit is not None:
            try:
                deinit()
            except Exception:   # noqa: BLE001 - a retired root, nothing to do
                pass

    # --- what the pump made ----------------------------------------------

    def produce(self, into):
        if self._driver is None or not self._spawned:
            return 0
        return self._driver.produce(into)

    def rest(self):
        driver = self._driver
        if driver is not None and hasattr(driver, "rest"):
            driver.rest()

    def status(self):
        """The block the loop writes. The DRIVER's, where it owns one.

        ``I2SOut`` spawns with a status bytearray of its own, so on
        a board the one this object allocated is never written to. Reading it
        anyway is the shape of bug that reports a healthy pump as
        ``error 0, fault 0`` for ever -- silence with a reassuring sentence.
        """
        driver = self._driver
        if driver is not None:
            owned = driver.status()
            if owned is not None:
                return owned
        return self._status

    def health(self):
        """One dict an app can put on a screen. Nothing here raises.

        The counters underneath this were each readable on their own and none
        of them had a reader, which is how `reentered()` came to be a number
        nobody could see (omnipython#38; audiocomponents#97 is the same shape
        one layer up and chose this surface first).

        The entries, and which of them is bad news:

        ``dropped``
            Blocks the output ring had no room for.
        ``skipped_frames``
            Frames the player skipped on its schedule because a late service
            tick needed more than the catch-up limit. Counts from pump start.
            A full transport queue can delay a write without adding to this
            count. A file keeps the samples but falls behind the clock.
        ``reentered``
            Ticks that arrived while something was rearranging who is
            sounding, and were turned away. **Not a hole.** The buffer under
            it is hundreds of milliseconds deep and the next tick does what
            this one did not. A number that climbs says the app's timer is
            faster than its own rearrangement, which is worth knowing and is
            not worth an exception.
        ``starved``
            Silence the output supplied when audio arrived late. A USB host
            speaker counts padded packets from stream open, including startup.
            An I2S output counts bytes. Either can rise while ``dropped`` stays
            at zero. Compare readings over the interval of interest.
        ``starved_unit``
            ``"packets"`` for a USB host speaker, ``"bytes"`` for I2S, or
            ``None`` when the counter is unavailable.
        ``starved_available``
            True when the output measured silence, even when it measured
            zero. Otherwise a caller can estimate gaps from the byte counts.
        ``slowest_us``
            The longest the pump took to pull one block. Longer than a block
            lasts means the graph is too heavy for this processor.
        ``busy_us`` / ``audio_us``
            Microseconds the pump has spent pulling blocks, and the
            microseconds of audio those blocks hold. What ``busy_us`` grows by
            over a stretch, divided by what ``audio_us`` grows by, is the share
            of real time the graph takes to render: near 1 and the next dense
            passage will be late. A pause adds to neither. It is wall time, so
            it includes any time a higher-priority task held the pump's core
            in the middle of a pull. On a Bluetooth output, where the pump runs
            below the radio tasks, that can be most of it: it is headroom, not
            what the pump takes from the rest of the program.
        ``cedes``
            Times a pump that was behind gave its core to the tasks under it,
            so that Bluetooth and Wi-Fi keep running. 0 on a firmware without
            the hook.
        ``waited`` / ``waited_us``
            Times the pump slept because the ring was full, and how long in
            total. On a desktop this is the number that says the ring really
            is the pace: **a pump that never waits is a pump nothing is
            holding back**, which on a desktop meant it was dropping.
        ``blocks`` / ``bytes``
            Blocks and bytes counted since the pump was spawned. Outputs
            that convert samples count bytes in the converted format.
        ``sink_bytes`` / ``dma_bytes`` / ``sink_timeouts``
            Bytes written to the output, bytes clocked out by I2S and
            writes that timed out. Zero where the output has no such count.
        ``clients``
            Players and streams sharing the pump. Two means a root Mixer.
        ``running``
            Whether the loop is live. False with ``fault`` None just means
            nothing is playing.
        ``ahead_ms``
            How much audio the ring holds when full: the floor under
            note-to-sound latency on this driver.
        ``fault`` / ``blocked``
            The last refusal as a sentence, and whether it is still refusing.
            While ``blocked`` is true, `AudioOut.play` raises
            `audiodev.AudioPumpError` with that reason.
        """
        mod = module()
        driver = self._driver
        report = {
            "clients": len(self._clients),
            "reentered": reentered(),
            "dropped": 0,
            "skipped_frames": self._skipped_frames if self._spawned else 0,
            "starved": 0,
            "starved_available": False,
            "starved_unit": None,
            "slowest_us": 0,
            "busy_us": 0,
            "audio_us": 0,
            "cedes": 0,
            "waited": 0,
            "waited_us": 0,
            "blocks": 0,
            "bytes": 0,
            "sink_bytes": 0,
            "dma_bytes": 0,
            "sink_timeouts": 0,
            "running": bool(mod is not None and self._spawned
                            and mod.running()),
            "ahead_ms": None,
            "fault": self._fault,
            "blocked": self._blocked,
        }
        if driver is not None:
            getter = getattr(driver, "dropped", None)
            if getter is not None:
                try:
                    report["dropped"] = getter()
                except Exception:    # noqa: BLE001 - a health call never raises
                    pass
            getter = getattr(driver, "starved", None)
            if getter is not None:
                try:
                    silence = getter()
                    if silence is not None:
                        report["starved_unit"] = getattr(driver, "starved_unit", "bytes")
                        report["starved"] = silence
                        report["starved_available"] = True
                except Exception:    # noqa: BLE001
                    pass
            getter = getattr(driver, "waited", None)
            if getter is not None:
                try:
                    report["waited"], report["waited_us"] = getter()
                except Exception:    # noqa: BLE001
                    pass
            getter = getattr(driver, "ahead_ms", None)
            if getter is not None:
                try:
                    report["ahead_ms"] = getter()
                except Exception:    # noqa: BLE001
                    pass
        if mod is not None and self._spawned:
            try:
                w = struct.unpack("<%dQ" % mod.STATUS_WORDS, self.status())
                report["blocks"] = w[0]
                report["bytes"] = w[1]
                report["slowest_us"] = w[20]
                report["busy_us"] = w[12]
                report["sink_timeouts"] = w[14]
                report["sink_bytes"] = w[15]
                if len(w) > 21:
                    report["dma_bytes"] = w[21]
                report["audio_us"] = self._audio_us(w[1])
                if len(w) > 34:
                    report["cedes"] = w[34]
            except Exception:        # noqa: BLE001
                pass
        return report

    def _audio_us(self, pulled):
        """Microseconds of audio in *pulled* bytes counted by the pump.

        From the bytes, not the pump's own clock, which it writes only when a
        run ends."""
        if not self._clients:
            return 0
        sample = self._clients[0].sample
        rate = getattr(sample, "sample_rate", 0)
        frame = getattr(self._driver, "pump_frame_bytes", 0)
        if not frame:
            frame = (getattr(sample, "channel_count", 0)
                     * getattr(sample, "bits_per_sample", 16) // 8)
        if not frame or not rate:
            return 0
        return pulled * 1000000 // (frame * rate)

    def died(self):
        """The reason the pump stopped by itself, as a sentence, or None."""
        mod = module()
        if mod is None or not self._spawned or mod.running():
            return None
        status = self.status()
        w = struct.unpack("<%dQ" % mod.STATUS_WORDS, status)
        if not w[5] and not w[24]:
            return STOPPED
        why = _FAULTS.get(w[24]) or _ERRORS.get(w[5])
        return why or "the pump stopped (error %d, fault %d)" % (w[5], w[24])

    def fault(self):
        """The last reason the pump stopped or refused a graph, or None.

        It is a record, not a verdict: it survives the teardown that repairs
        the pump, so an app can still say what happened after the speaker has
        come back. `blocked` is the one to ask before deciding whether
        to reach for the pump at all.
        """
        return self._fault

    def refusal(self):
        """The exception behind `fault`, or None.

        ``I2SOut.retarget`` raises a ``ValueError`` naming which
        refusal it is; flattening it to `str()` was the whole of what a
        caller could see (audioif#2). A caller that took the ``False`` can
        re-raise this or test its type.
        """
        return self._refusal

    def blocked(self):
        """True while the pump will refuse every `play`.

        Set when a fault lands on a pump that is still holding something --
        a thread, a channel, a half-swapped tail. Cleared by the teardown,
        which is the repair, or by `clear_fault`.
        """
        return self._blocked

    def clear_fault(self):
        """Forget the last fault and let the next `play` try again."""
        was = self._fault
        self._fault = None
        self._refusal = None
        self._blocked = False
        return was

    def _note(self, exc):
        self._fault = str(exc)
        self._refusal = exc
        self._blocked = True

    def note_fault(self, why, blocking=True):
        """Record a refusal somebody else caught.

        `blocking=False` records it WITHOUT closing the door: the sentence is
        on `fault()` for whoever reports it, and the next `play()` tries
        again. That is what a transient loss wants -- a pump that lost one
        race with a busy CPU is not a pump that cannot pump this graph, and
        nothing else ever clears `_blocked` on this path (omnipython#52).
        """
        self._fault = why
        self._refusal = None
        self._blocked = bool(blocking)

    def shutdown(self):
        _enter()
        try:
            self._shutdown()
        finally:
            _leave()

    def _shutdown(self):
        mod = module()
        self._clients = []
        self._root = None
        self._release_retired()
        driver = self._driver
        if self._spawned and mod is not None:
            # Through the driver: on a board the pump belongs to the I2SOut,
            # and calling audiopump.shutdown() behind it leaves that object
            # believing it is still playing until something reads `playing`.
            if driver is not None:
                driver.halt()
            else:
                mod.shutdown()
        self._spawned = False
        self._driver = None
        # The teardown IS the repair. Whatever the fault was, what is left
        # after this has no clients, no thread, no driver and no channel, so
        # there is nothing for the next play() to trip over. The sentence
        # stays on `fault()` for whoever wants to report it; what goes is the
        # refusal that used to outlive it (omnipython#45).
        self._blocked = False
        if driver is not None:
            driver.close()


_owner = None


def owner():
    """The process's one `Pump`."""
    global _owner
    if _owner is None:
        _owner = Pump()
    return _owner


def forget():
    """Drop the pump and everything on it. For tests and soft-reset paths."""
    global _owner
    if _owner is not None:
        try:
            _owner.shutdown()
        except Exception:    # noqa: BLE001
            pass
    _owner = None
