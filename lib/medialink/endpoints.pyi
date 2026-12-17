# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Choose a medialink peer from a picker: its speaker, its microphone or its camera."""

from types import TracebackType
from typing import Any, Callable

import endpointkit
from typing_extensions import Self

from medialink.link import Link

AUDIO_OUT: str
AUDIO_IN: str
CAMERA: str

class Peers:
    """The medialink peers on the network, and the links open to them."""

    discovery: Any | None
    found: dict[str, tuple[str, int]]
    version: int
    hello_tries: int
    def __init__(
        self,
        discovery: Any = None,
        find_s: int | float = 1,
        every_ms: int = 10000,
        skip: str | None = None,
        make_transport: Callable[[], Any] | None = None,
        hello_tries: int = 3,
        background: bool | None = None,
    ) -> None: ...
    def look(self) -> None:
        """Say a person is looking at the list: `refresh` searches only for the next two seconds."""
    def refresh(self, force: bool = False) -> bool:
        """Search for peers when someone looked lately and `every_ms` have passed; True when the list changed."""
    def names(self) -> list[str]: ...
    def connected(self, name: str) -> bool: ...
    def acquire(self, name: str) -> Link:
        """The link to `name`, said hello to once however many endpoints hold it."""
    def release(self, name: str) -> None: ...
    def link(self, name: str) -> Link | None: ...
    def close(self) -> None: ...

class AudioSink:
    """Sound sent to a peer: `write` 16-bit PCM and the peer plays it."""

    link: Link
    closed: bool
    def __init__(self, link: Link, codec: Any = None) -> None: ...
    def write(self, pcm: bytes | bytearray | memoryview) -> int | None:
        """Send `pcm`; its length, or None while the peer holds the floor."""
    def close(self) -> None: ...
    deinit = close
    def __enter__(self) -> Self: ...
    def __exit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None: ...

class AudioSource:
    """Sound a peer sends: `read` hands out what has arrived as 16-bit PCM."""

    link: Link
    closed: bool
    def __init__(self, link: Link) -> None: ...
    def read(self) -> bytes | None: ...
    def close(self) -> None: ...
    deinit = close
    def __enter__(self) -> Self: ...
    def __exit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None: ...

class PeerCamera:
    """A peer's camera: `take` is the newest whole JPEG it has sent."""

    closed: bool
    def __init__(self, link: Link) -> None: ...
    def take(self) -> bytes | None: ...
    def close(self) -> None: ...
    deinit = close
    def __enter__(self) -> Self: ...
    def __exit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None: ...

class PeerSpeakers(endpointkit.Provider):
    """The peers' speakers under ``audio.out``."""

    label: str
    opens: Any
    held: set[str]
    peers: Peers
    def __init__(self, peers: Peers) -> None: ...
    def look(self) -> None:
        """Say a person is looking at the list, so the next `poll` searches."""
    def open(self, endpoint: endpointkit.Endpoint) -> AudioSink: ...

class PeerMicrophones(endpointkit.Provider):
    """The peers' microphones under ``audio.in``."""

    label: str
    opens: Any
    held: set[str]
    peers: Peers
    def __init__(self, peers: Peers) -> None: ...
    def look(self) -> None:
        """Say a person is looking at the list, so the next `poll` searches."""
    def open(self, endpoint: endpointkit.Endpoint) -> AudioSource: ...

class PeerCameras(endpointkit.Provider):
    """The peers' cameras under ``camera``."""

    label: str
    opens: Any
    held: set[str]
    peers: Peers
    def __init__(self, peers: Peers) -> None: ...
    def look(self) -> None:
        """Say a person is looking at the list, so the next `poll` searches."""
    def open(self, endpoint: endpointkit.Endpoint) -> PeerCamera: ...

def register(
    registry: endpointkit.Registry | None = None, discovery: Any = None, skip: str | None = None, **settings: Any
) -> Peers:
    """Register the peers' speakers, microphones and cameras once."""

def open_sink(registry: endpointkit.Registry | None = None) -> AudioSink: ...
def open_source(registry: endpointkit.Registry | None = None) -> AudioSource: ...
def open_camera(registry: endpointkit.Registry | None = None) -> PeerCamera: ...
