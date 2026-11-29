# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Show a board in a computer's Network folder, and find what's on the network, with SSDP."""

from typing import Any

GROUP: str
PORT: int
DESCRIPTION_PORT: int
MAX_AGE: int
ANNOUNCE_MS: int
POLL_MS: int
NAME_HEADER: str

def device_type(kind: str) -> str:
    """The UPnP device type for *kind*."""

def own_address() -> str | None:
    """This device's IPv4 address on its network, or None when it has none."""

class Search:
    """An SSDP question you send and read the answers to without blocking."""

    st: str
    mx: int
    def __init__(self, st: str = "ssdp:all", mx: int = 1, sock: Any = None) -> None: ...
    def send(self) -> None:
        """Ask the network."""
    def read(self) -> list[dict[str, str]]:
        """The answers waiting now."""
    def close(self) -> None:
        """Close the socket."""

def search(st: str | None = None, kind: str | None = None, seconds: float = 2.0) -> list[dict[str, str]]:
    """Ask the network what's there and wait *seconds* for the answers."""

class Entry:
    """One thing a board shows in the Network folder."""

    name: str
    kind: str
    type: str
    uuid: str
    url: str | None
    model: str | None
    port: int | None
    path: str
    headers: dict[str, str]
    listed: bool
    def __init__(
        self,
        service: Any,
        name: str,
        url: str | None,
        kind: str,
        port: int | None,
        path: str,
        model: str | None,
        uuid: str | None,
        headers: dict[str, str] | None = None,
        listed: bool = True,
    ) -> None: ...
    def location(self, host: str | None = None) -> str:
        """The URL of this entry's description."""
    def description(self, host: str | None = None) -> bytes:
        """The UPnP description XML that `location` serves."""
    def announce(self) -> None:
        """Say this entry is here."""
    def withdraw(self) -> None:
        """Take this entry off the network now."""
    @property
    def advertised(self) -> bool:
        """True until `withdraw`."""

def advertise(
    name: str,
    url: str | None = None,
    kind: str = "board",
    *,
    port: int | None = None,
    path: str = "/description.xml",
    model: str | None = None,
    uuid: str | None = None,
    headers: dict[str, str] | None = None,
    listed: bool = True,
) -> Entry:
    """Show *name* in the Network folder of computers on this network."""

def entries() -> list[Entry]:
    """The entries advertised now."""
