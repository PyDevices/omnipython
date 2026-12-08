# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Bluetooth audio as a board's audio outputs and inputs: speakers, a phone, a headset."""

from typing import Any

import endpointkit
from audiodev import AudioFormat, PCMInput, PCMOutput
from audiodev.sample_out import AudioOut

INQUIRY_MS: int
RECALL_MS: int
RECALL_MAX_MS: int
SINK_BUFFER_MS: int
CALL_BUFFER_MS: int
LATE_MS: int
FOLLOW_MS: int

class SourceOutput(PCMOutput):
    """A Bluetooth A2DP source as an audiodev ``PCMOutput``."""

    source: Any
    dropped: int
    def __init__(self, source: Any, format: AudioFormat, **kwargs: Any) -> None: ...
    def stats(self) -> dict[str, int]:
        """The source's counters and ``dropped``, in bytes."""

class BluetoothOut(endpointkit.Provider):
    """Bluetooth headphones and speakers, under ``audio.out``."""

    bc: Any
    inquiry_ms: int
    finder: Any
    source: Any
    def __init__(self, module: Any = None, inquiry_ms: int = ..., finder: Any = None) -> None: ...
    @property
    def bt(self) -> Any:
        """The radio, once something has needed it; None before."""
    @property
    def known(self) -> list[list[Any]]:
        """[address, name] of each speaker found, in the order found."""
    def scan(self) -> list[endpointkit.Endpoint]: ...
    def poll(self) -> list[endpointkit.Endpoint] | None: ...
    def apply(self, endpoint: endpointkit.Endpoint, chosen: bool) -> None: ...
    def open_out(self, endpoint: endpointkit.Endpoint, format: AudioFormat | None = None, *,
                 latency: str | None = None, **kwargs: Any) -> AudioOut:
        """The chosen speaker as an ``audiodev.AudioOut``."""
    def stop(self) -> None: ...

class SinkInput(PCMInput):
    """A Bluetooth A2DP sink as an audiodev ``PCMInput``."""

    sink: Any
    def __init__(self, sink: Any, format: AudioFormat, **kwargs: Any) -> None: ...
    def stats(self) -> dict[str, int]:
        """The sink's counters, in frames."""

class BluetoothIn(endpointkit.Provider):
    """The board as a Bluetooth speaker, under ``audio.in``."""

    bc: Any
    finder: Any
    buffer_ms: int
    sink: Any
    users: list[str]
    def __init__(self, module: Any = None, finder: Any = None, buffer_ms: int = ...) -> None: ...
    def start(self, user: str) -> Any:
        """Start the sink for *user* (a kind) if it isn't running; returns it."""
    def release(self, user: str) -> None:
        """Let the sink go for *user*; it stops once nothing else uses it."""
    def peer_name(self, addr: bytes) -> str | None:
        """The connected sender's name when it is *addr*, or None."""
    def scan(self) -> list[endpointkit.Endpoint]: ...
    def poll(self) -> list[endpointkit.Endpoint] | None: ...
    def apply(self, endpoint: endpointkit.Endpoint, chosen: bool) -> None: ...
    def open_in(self, endpoint: endpointkit.Endpoint, format: AudioFormat | None = None, **kwargs: Any) -> SinkInput:
        """What the sender plays, as a `SinkInput`."""
    def stop(self) -> None: ...

MEDIA: str
MEDIA_TITLE: str
MEDIA_ICON: str

class Remote:
    """What a phone plays to the board, and its controls (AVRCP)."""
    sink: Any
    def __init__(self, sink: Any) -> None: ...
    @property
    def connected(self) -> bool: ...
    @property
    def peer_name(self) -> str: ...
    @property
    def playing(self) -> bool: ...
    @property
    def status(self) -> str | None: ...
    @property
    def title(self) -> str: ...
    @property
    def artist(self) -> str: ...
    @property
    def album(self) -> str: ...
    @property
    def duration(self) -> int | None: ...
    @property
    def position(self) -> int | None: ...
    def track(self) -> dict[str, Any]: ...
    @property
    def volume(self) -> int: ...
    @volume.setter
    def volume(self, percent: int) -> None: ...
    def play(self) -> None: ...
    def pause(self) -> None: ...
    def toggle(self) -> None: ...
    def next(self) -> None: ...
    def previous(self) -> None: ...

class BluetoothRemote(endpointkit.Provider):
    """What a phone plays to the board, under ``media``, with its controls."""
    sink: BluetoothIn
    def __init__(self, sink: BluetoothIn) -> None: ...
    def scan(self) -> list[endpointkit.Endpoint]: ...
    def poll(self) -> list[endpointkit.Endpoint] | None: ...
    def apply(self, endpoint: endpointkit.Endpoint, chosen: bool) -> None: ...
    def open(self, endpoint: endpointkit.Endpoint) -> Remote: ...
    def stop(self) -> None: ...

def open_remote(endpoint: endpointkit.Endpoint) -> Remote:
    """The `Remote` behind a chosen ``media`` endpoint of this module."""

class CallInput(PCMInput):
    """A call's incoming audio as an audiodev ``PCMInput``."""

    unit: Any
    def __init__(self, unit: Any, format: AudioFormat | None = None, **kwargs: Any) -> None: ...

class CallOutput(PCMOutput):
    """A call's outgoing audio as an audiodev ``PCMOutput``."""

    unit: Any
    dropped: int
    def __init__(self, unit: Any, format: AudioFormat | None = None, **kwargs: Any) -> None: ...

class CallIn(endpointkit.Provider):
    """A phone's calls under ``audio.in``: the caller's voice."""

    role: Any
    sink: BluetoothIn | None
    def __init__(self, role: Any, sink: BluetoothIn | None = None) -> None: ...
    def open_in(self, endpoint: endpointkit.Endpoint, format: AudioFormat | None = None, **kwargs: Any) -> CallInput:
        """The caller's voice as a `CallInput`."""

class CallOut(endpointkit.Provider):
    """A phone's calls under ``audio.out``: what the board sends the caller."""

    role: Any
    sink: BluetoothIn | None
    def __init__(self, role: Any, sink: BluetoothIn | None = None) -> None: ...
    def open_out(self, endpoint: endpointkit.Endpoint, format: AudioFormat | None = None, *,
                 latency: str | None = None, **kwargs: Any) -> AudioOut:
        """What the board sends the caller, as an ``audiodev.AudioOut``."""

class HeadsetIn(endpointkit.Provider):
    """Headsets' microphones under ``audio.in``, with the board as their phone."""

    role: Any
    want: str | None
    def __init__(self, role: Any) -> None: ...
    def open_in(self, endpoint: endpointkit.Endpoint, format: AudioFormat | None = None, **kwargs: Any) -> CallInput:
        """The headset's microphone as a `CallInput`."""

class HeadsetOut(endpointkit.Provider):
    """Headsets' earpieces under ``audio.out``, with the board as their phone."""

    role: Any
    want: str | None
    def __init__(self, role: Any) -> None: ...
    def open_out(self, endpoint: endpointkit.Endpoint, format: AudioFormat | None = None, *,
                 latency: str | None = None, **kwargs: Any) -> AudioOut:
        """The headset's earpiece as an ``audiodev.AudioOut``."""

def register(registry: endpointkit.Registry | None = None) -> list[endpointkit.Provider]:
    """Register a provider for each Bluetooth audio role this firmware's btclassic has, once; returns them."""
