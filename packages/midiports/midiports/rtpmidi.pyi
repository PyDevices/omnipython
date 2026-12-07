# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""MIDI over UDP networks using AppleMIDI / RTP-MIDI (RFC 6295)."""

from typing import Callable, Sequence

from _typeshed import ReadableBuffer, WriteableBuffer

from . import PortIn, PortOut

DEFAULT_PORT: int
SERVICE_TYPE: str
PROTOCOL: str
QUEUE_LIMIT: int
SYNC_MS: int
PEER_TIMEOUT_MS: int
INVITE_RETRY_MS: int
DISCOVER_INTERVAL_MS: int
DISCOVER_TIMEOUT_MS: int
RS_INTERVAL_MS: int
MDNS_RETRY_MS: int

def available() -> bool:
    """True when UDP sockets can be opened on this runtime, without starting Wi-Fi or mDNS."""

def discover(timeout_ms: int = 1000) -> tuple[tuple[str, str, int], ...]:
    """Discover ``_apple-midi._udp`` services on the local network."""

def encode_invitation(cmd: bytes, token: int, ssrc: int, name: str | bytes = "", version: int = 2) -> bytes:
    """Encode an AppleMIDI ``IN``, ``OK``, ``NO`` or ``BY`` packet."""

def encode_sync(ssrc: int, count: int, ts1: int, ts2: int = 0, ts3: int = 0) -> bytes:
    """Encode an AppleMIDI ``CK`` clock-synchronization packet."""

def encode_feedback(ssrc: int, seq: int) -> bytes:
    """Encode an AppleMIDI ``RS`` receiver-feedback packet."""

def decode_applemidi(data: ReadableBuffer) -> tuple[object, ...] | None:
    """Decode an AppleMIDI control packet, or ``None`` if not a valid control packet."""

def encode_rtp_midi(
    seq: int,
    ts: int,
    ssrc: int,
    messages: Sequence[bytes | bytearray],
    *,
    journal: ReadableBuffer = b"",
    deltas: Sequence[int] | None = None,
) -> bytes:
    """Encode an RFC 6295 RTP-MIDI packet from whole MIDI messages."""

def decode_rtp_midi(
    data: ReadableBuffer,
    peer_state: object = None,
    *,
    apply_journal: bool = False,
) -> tuple[int, int, int, list[tuple[int, bytes]]] | None:
    """Decode an RFC 6295 RTP-MIDI packet."""

class RtpMidiIn(PortIn):
    name: str
    direction: str
    ssrc: int
    journal: bool
    queue_limit: int
    peer_timeout_ms: int
    state: str
    links: int
    dropped: int
    error: BaseException | None
    mdns_error: BaseException | None
    port: int
    data_port: int
    def __init__(
        self,
        name: str | None = None,
        *,
        port: int = 5004,
        advertise: bool = True,
        journal: bool = True,
        queue_limit: int = 256,
        stamps: int = 64,
        peer_timeout_ms: int = 30000,
    ) -> None: ...
    @property
    def peers(self) -> tuple[tuple[int, str, str, int], ...]: ...
    def write(self, buf: ReadableBuffer, nbytes: int | None = None) -> int: ...
    def any(self) -> int: ...
    def readinto(self, buf: WriteableBuffer, nbytes: int | None = None) -> int | None: ...
    def read(self, nbytes: int | None = None) -> bytes | None: ...

class RtpMidiClientIn(RtpMidiIn):
    sync_ms: int
    discover_interval_ms: int
    discover_timeout_ms: int
    misses: int
    def __init__(
        self,
        name: str | None = None,
        *,
        host: str | None = None,
        port: int = 5004,
        journal: bool = True,
        queue_limit: int = 256,
        stamps: int = 64,
        sync_ms: int = 5000,
        peer_timeout_ms: int = 30000,
        discover_interval_ms: int = 2000,
        discover_timeout_ms: int = 200,
        discover_fn: Callable[[int], tuple[tuple[str, str, int], ...]] | None = None,
    ) -> None: ...

class RtpMidiOut(PortOut):
    link: RtpMidiIn
    def __init__(self, link: RtpMidiIn) -> None: ...

def ports(
    name: str | None = None,
    *,
    port: int = 5004,
    advertise: bool = True,
    journal: bool = True,
    queue_limit: int = 256,
    stamps: int = 64,
    peer_timeout_ms: int = 30000,
) -> tuple[RtpMidiIn, RtpMidiOut]:
    """``(midi_in, midi_out)``: listen for AppleMIDI peers on ``port`` / ``port + 1``."""

host_ports = ports

def connect_ports(
    name: str | None = None,
    *,
    host: str | None = None,
    port: int = 5004,
    journal: bool = True,
    queue_limit: int = 256,
    stamps: int = 64,
    sync_ms: int = 5000,
    peer_timeout_ms: int = 30000,
    discover_interval_ms: int = 2000,
    discover_timeout_ms: int = 200,
    discover_fn: Callable[[int], tuple[tuple[str, str, int], ...]] | None = None,
) -> tuple[RtpMidiClientIn, RtpMidiOut]:
    """``(midi_in, midi_out)``: initiate an AppleMIDI session to a host."""
