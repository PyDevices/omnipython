# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Drive sample playback through the native audio pump."""

from array import array
from collections.abc import Callable
from typing import Any, Literal, Protocol

from typing_extensions import Self

from audiodev import (
    AnalogWire,
    AudioFormat,
    DACWire,
    I2SWire,
    PCMInput as PCMInput,
    PCMOutput as PCMOutput,
    PDMWire,
)

GET_BUFFER_DONE: int
GET_BUFFER_MORE_DATA: int
SOURCE_RAN_OUT: str
STOPPED: str
OUTPUT_CLOSED: str

class _AudioSample(Protocol):
    """A CircuitPython-shaped audiosample."""

    @property
    def sample_rate(self) -> int: ...
    @property
    def channel_count(self) -> int: ...
    @property
    def bits_per_sample(self) -> int: ...

class StartFailed(RuntimeError):
    """The pump did not take a graph this time."""

FILE_BACKED: tuple[str, ...]

def module() -> Any:
    """The `audiopump` C module, or `None`."""
def driver() -> Any:
    """The `_audioif` C module (the pump's platform driver), or `None`."""
def busio() -> Any:
    """The `I2SOut` provider, `audioutility` or `audiobusio`, or `None`."""
def dac() -> Any:
    """The DAC `AudioOut` provider, `audioutility` or `audioio`, or `None`."""
def driver_name() -> str:
    """Which platform driver the engine bound: esp32, pthread, win32, none."""
def available(feature: str | None = None) -> bool:
    """True for a usable pump, or for a feature such as ``"Ring"`` or ``"Decode"``."""

class _Ring(_AudioSample, Protocol):
    def write(self, buffer: bytes | bytearray | memoryview | array, /) -> int: ...
    def space(self) -> int: ...
    def level(self) -> int: ...
    def stats(self) -> tuple[int, int, int, int, int, int, int, int, int, int]: ...
    def clear(self) -> None: ...
    def from_usb(self, endpoint: int, packet: int | None, /) -> None: ...
    def deinit(self) -> None: ...

class _DriftResampler(_AudioSample, Protocol):
    target: int
    @property
    def ppm(self) -> float: ...
    @property
    def fill(self) -> float: ...
    @property
    def rate(self) -> float: ...
    @property
    def underruns(self) -> int: ...
    def reset(self) -> None: ...
    def deinit(self) -> None: ...

class _Tap(Protocol):
    def readinto(self, buffer: bytearray | memoryview | array, /) -> int: ...
    def stats(self) -> tuple[int, int, int, int, int, int]: ...

def Ring(
    *, sample_rate: int = 48000, channel_count: int = 2, frames: int = 256, capacity: int = 4
) -> _Ring:
    """Make a signed 16-bit audio sample that accepts PCM with ``write()``."""
def DriftResampler(
    ring: _Ring,
    *,
    sample_rate: int | None = None,
    target: int | None = None,
    max_ppm: int = 1000,
    bandwidth: float | None = None,
) -> _DriftResampler:
    """Play a `Ring` filled on another clock, keeping ``target`` frames queued."""
def Tap(*, frames: int = 2048, channel_count: int = 2) -> _Tap:
    """Keep the latest signed 16-bit output frames for a meter or recorder."""
def tap(probe: _Tap | None = ...) -> _Tap | None:
    """Read the current `Tap`, attach one, or detach it with None."""
def running() -> bool:
    """True while the engine is pulling a graph, whoever started it."""
def park(timeout_us: int = 100000) -> bool:
    """Hold the graph at a block boundary. False means the wait timed out."""
def unpark() -> None:
    """Release a hold or withdraw a pending `park` request."""
def lock_stats() -> tuple[int, int, int, int, int, int, int]:
    """Return lock counts and wait times for the pump and control thread."""

class OfflineRenderer:
    """Render one block at a time while no player owns the pump."""

    def __init__(self, ring_bytes: int) -> None: ...
    def pull_into(self, sample: _AudioSample, into: bytearray | memoryview | array) -> int:
        """Render one block into a writable buffer. Return the bytes copied."""

def on_board() -> bool:
    """True when the pump owns a peripheral, rather than a ring."""
def speaker() -> bool:
    """True when the pump can play to the computer's speaker itself (Windows)."""
def c_sink() -> bool:
    """True when the pump can write to an output's C sink from its own thread."""

class SpeakerWire:
    """The wire `BusioDriver` builds a desktop speaker output on."""

    port: int
    sck: int
    ws: int
    sd: int
    mck: None
    mck_fs: None
    sd_in: None
    sink: str
    def __init__(self, sink: str = "wasapi") -> None: ...

def duplex() -> bool:
    """True when this firmware can record while it plays, on one I2S port."""
def clock_running() -> bool:
    """True while the pump's driver has an I2S channel open on this board."""
def threaded() -> bool:
    """True where `spawn()` puts the pull loop on a thread of its own."""
def backpressure() -> bool:
    """True where a full output ring makes the pump wait instead of dropping."""
def now() -> int:
    """Frames the pump has pulled since it started, or 0 without one."""
def events(capacity: int = 96) -> Any:
    """The pump's event queue, or `None` on a build with no pump."""
def ring_bytes(frame_size: int, chunk_bytes: int = 0, max_block: int = 0) -> int:
    """How deep the desktop output ring is, for `frame_size`-byte frames."""
def block_size(sample: _AudioSample) -> int:
    """Bytes in one pull of `sample`, or 0 if it cannot be asked."""
def rearranging() -> bool:
    """True while something is rearranging the pump. A tick must not pull."""
def reentered() -> int:
    """Ticks turned away because something was rearranging the pump."""
def health() -> dict[str, Any] | None:
    """The process pump's `Pump.health`, or `None` when there is no pump."""
def retarget(mod: Any, sample: _AudioSample, loop: bool = False) -> None:
    """Swap a live pump's tail, carrying the output's loop flag with it."""
def pumpable(sample: _AudioSample) -> bool:
    """True when the pump can pull `sample` itself."""

class Prefetch:
    """A file-backed sample fed into a PCM ring or a native Vorbis worker."""

    sample: _AudioSample
    loop: bool
    done: bool
    """Whether the file has reached its end."""
    wrote: int
    """PCM bytes produced, excluding padding."""
    block: int
    ring: Any
    """The playable Ring or Decode sample, or None after deinit."""
    def __init__(
        self,
        sample: _AudioSample,
        *,
        frames: int = 256,
        capacity: int = 6,
        loop: bool = False,
        min_bytes: int = 0,
    ) -> None: ...
    def service(self, limit: int | None = None) -> int:
        """Return PCM bytes written, or compressed bytes read by Decode.

        Decode sets its own refill size independently of ``limit``.
        """
    def fed(self) -> bool:
        """True when all decoded PCM has been handed to the ring."""
    def finished(self) -> bool:
        """True when the file has been read out and the ring has drained."""
    def deinit(self) -> None: ...

class _Driver:
    needs_service: bool
    def spawn(self, sample: _AudioSample, status: bytearray, loop: bool = False) -> None: ...
    def retarget(self, sample: _AudioSample, loop: bool = False) -> None: ...
    def halt(self) -> None: ...
    def pause(self) -> None:
        """Hold the pump at a block boundary: everything playing is paused."""
    def resume(self) -> None:
        """Let a held pump carry on."""
    def status(self) -> Any: ...
    def produce(self, into: bytearray | memoryview) -> int: ...
    def opened(self) -> bool: ...
    def close(self) -> None: ...

class RingDriver(_Driver):
    """Desktop: the pump fills a RAM ring, the interpreter drains it."""

    def __init__(self, frame_size: int, *, chunk_bytes: int = 0, max_block: int = 0) -> None: ...
    def ahead_ms(self, rate: int = 48000) -> float:
        """How much audio the ring holds when full, in milliseconds."""
    def spawn(self, sample: _AudioSample, status: bytearray, loop: bool = False) -> None: ...
    def dropped(self) -> int:
        """Blocks the ring had no room for."""
    def waited(self) -> tuple[int, int]:
        """`(times, microseconds)` the pump waited for this driver to drain."""
    def produce(self, into: bytearray | memoryview) -> int: ...
    def rest(self) -> None:
        """Stop the pump running ahead until the next `produce()`."""
    def close(self) -> None: ...

class ServiceDriver(RingDriver):
    """WebAssembly and CPython: there is no thread, so this tick is the pump."""

    def __init__(
        self, frame_size: int, *, chunk_bytes: int = 0, max_block: int = 0, ahead_ms: int = 0
    ) -> None: ...
    def spawn(self, sample: _AudioSample, status: bytearray, loop: bool = False) -> None: ...
    def produce(self, into: bytearray | memoryview) -> int: ...
    def rest(self) -> None: ...

class SinkDriver(_Driver):
    """The graph goes to an output's C sink, written by the pump's thread."""

    needs_service: bool
    transport: Any
    ahead_ms: int
    def __init__(self, transport: Any, ahead_ms: int | None = None) -> None: ...
    def spawn(self, sample: Any, status: bytearray, loop: bool = False) -> None: ...
    def retarget(self, sample: Any, loop: bool = False) -> None: ...
    def level(self) -> None:
        """Take the transport's volume and mute to the playing pump."""
    starved_unit: str
    def starved(self) -> int | None:
        """Packets the sink padded with silence, if it counts them."""
    def status(self) -> bytearray | None: ...
    def close(self) -> None: ...

class FixedI2SDriver(_Driver):
    """Play a fixed-format graph with an explicit I2S DMA ring."""

    def __init__(
        self, wire: I2SWire, fmt: AudioFormat, *, dma_desc: int, dma_frame: int, timeout_ms: int = 200
    ) -> None: ...
    def starved(self) -> int | None:
        """Bytes of silence counted by the I2S driver, if it counts them."""

class BusioDriver(_Driver):
    """Play through the native I2S or DAC output that owns the pump."""

    needs_service: bool
    wire: I2SWire | DACWire | SpeakerWire
    fmt: AudioFormat
    transport: Any
    volume: int
    out: Any
    def __init__(
        self,
        wire: I2SWire | DACWire,
        fmt: AudioFormat,
        *,
        power: Callable[[bool], Any] | None = None,
        volume: int | None = None,
        transport: Any = None,
    ) -> None: ...
    def open(self) -> None: ...
    def opened(self) -> bool: ...
    def spawn(self, sample: _AudioSample, status: bytearray, loop: bool = False) -> None: ...
    def retarget(self, sample: _AudioSample, loop: bool = False) -> None: ...
    def halt(self) -> None: ...
    def pause(self) -> None: ...
    def resume(self) -> None: ...
    def playing(self) -> bool: ...
    @property
    def pump_frame_bytes(self) -> int: ...
    def starved(self) -> int:
        """Bytes of silence the I2S output clocked while waiting for audio."""
    def status(self) -> Any: ...
    def close(self) -> None: ...

class PumpPCMInput(PCMInput):
    """Capture from the RX half of the pump's own I2S channel."""

    wire: I2SWire | PDMWire | AnalogWire
    ring_bytes: int
    timeout_ms: int
    def __init__(
        self,
        format: AudioFormat,
        *,
        wire: I2SWire | PDMWire | AnalogWire,
        ring_bytes: int = 20000,
        take: Literal["left", "right", "mix"] = "mix",
        timeout_ms: int = 1000,
        before_open: Callable[[], Any] | None = None,
        **kwargs: Any,
    ) -> None: ...
    def open(self) -> Self: ...
    def stats(self) -> dict[str, int]:
        """`captured` and `dropped` frames, and `waiting` bytes."""

def pcm_input(format: AudioFormat, **kwargs: Any) -> PumpPCMInput:
    """Build a `PumpPCMInput`."""

class PumpOutput:
    """A push stream on the pump, over a ring."""

    format: AudioFormat
    ring: Any
    def __init__(self, fmt: AudioFormat, *, frames: int = 256, capacity: int = 6) -> None: ...
    def write(self, buf: bytes | bytearray | memoryview) -> int: ...
    def space(self) -> int: ...
    def level(self) -> int: ...
    def drain(self) -> None: ...
    def deinit(self) -> None: ...

def attach_stream(
    fmt: AudioFormat, *, driver: _Driver | None = None, frames: int = 256, capacity: int = 6
) -> PumpOutput:
    """Put a push stream on the pump beside whatever else is sounding."""

class PumpPCMOutput(PCMOutput):
    """A `PCMOutput` that writes into the pump, for a board whose pump owns the output."""

    wire: I2SWire | DACWire
    buffer_ms: int | None
    audio_power: Callable[[bool], Any] | None
    def __init__(
        self,
        format: AudioFormat,
        *,
        wire: I2SWire | DACWire,
        audio_power: Callable[[bool], Any] | None = None,
        frames: int = 256,
        capacity: int = 6,
        buffer_ms: int | None = None,
    ) -> None: ...
    def space(self) -> int: ...
    def queued_size(self) -> int: ...
    def is_active(self) -> bool: ...

class _Client:
    owner: object
    sample: _AudioSample
    paused: bool
    loop: bool
    def __init__(self, owner: object, sample: _AudioSample, loop: bool = False) -> None: ...

class Pump:
    """The one pump, and who is sounding through it."""

    def __init__(self) -> None: ...
    def events(self, capacity: int = 96) -> Any:
        """The pump's event queue, or `None` on a build without a pump."""
    def clients(self) -> int: ...
    def format(self) -> tuple[int, int] | None: ...
    def play(
        self,
        owner: object,
        sample: _AudioSample,
        driver: _Driver | None = None,
        loop: bool = False,
        raises: bool = False,
    ) -> bool:
        """Put `owner`'s `sample` on the pump. Returns `True` when it sounds."""
    def stop(self, owner: object) -> None: ...
    def pause(self, owner: object) -> None: ...
    def resume(self, owner: object) -> None: ...
    def paused(self) -> bool: ...
    def produce(self, into: bytearray | memoryview) -> int: ...
    def rest(self) -> None: ...
    def status(self) -> bytearray:
        """The status block the loop writes."""
    def health(self) -> dict[str, Any]:
        """Pump counters, including dropped blocks and ``skipped_frames`` since pump start. Nothing here raises."""
    def died(self) -> str | None:
        """The reason the pump stopped by itself, as a sentence, or `None`."""
    def fault(self) -> str | None:
        """The last reason the pump stopped or refused a graph, or `None`."""
    def refusal(self) -> BaseException | None:
        """The exception behind `fault`, or `None`."""
    def blocked(self) -> bool:
        """True while the pump will refuse every `play`."""
    def clear_fault(self) -> str | None:
        """Forget the last fault and let the next `play` try again."""
    def note_fault(self, why: str, blocking: bool = True) -> None:
        """Record a refusal somebody else caught."""
    def shutdown(self) -> None: ...

def owner() -> Pump:
    """The process's one `Pump`."""
def forget() -> None:
    """Drop the pump and everything on it."""
