# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Bluetooth MIDI controllers near a board, listed by name to play it with."""

from collections.abc import Callable
from typing import Any

from . import PortIn, PortInfo, PortOut

SCAN_MS: int
NAMES: dict[str, str]

def possible() -> bool:
    """True where the board can connect to BLE-MIDI devices: Bluetooth LE and ``bledev``."""

class Nearby:
    """The BLE-MIDI devices near the board, as a backend `midiports.endpoints.HostMidi` lists."""

    NAMES: dict[str, str]
    scan_ms: int
    found: list[str]
    recalled: list[str]
    devices: dict[str, Any]
    error: str | None
    def __init__(self, adapter: Any = None, scan_ms: int = ..., connect: Callable[[str], tuple[Any, Any]] | None = None) -> None: ...
    def adapter(self) -> Any: ...
    def available(self) -> list[PortInfo]:
        """Each device found, chosen before, or open, both ways round."""
    def changes(self) -> int:
        """A number that changes whenever the list does."""
    def look(self) -> None:
        """Look for devices for `scan_ms`, unless a look is under way."""
    def recall(self, local_id: str) -> bool:
        """A device chosen before: listed from now on, and looked for when it's opened."""
    def open_port(self, info: PortInfo) -> PortIn | PortOut:
        """One direction of the device's link, connecting if neither is open."""
    def linked(self, info: PortInfo) -> bool:
        """Whether the board has reached the device ``info`` names (a chosen one may still be looking)."""
    def service(self) -> None:
        """Run the looks' and the links' tasks while nothing reads them."""
