# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Network MIDI sessions on the local network, as endpoints to join."""

from typing import Callable

from . import PortIn, PortInfo, PortOut

ASK: str
KEEP_ASKING: bool
ASKING: dict[str, str]
LOOK_MS: int
RECALL_LOOK_MS: int

def possible() -> bool:
    """Whether this device can look for sessions: UDP sockets and an ``mdns`` module."""

def state() -> str:
    """``"idle"``, or ``"none"`` after a look that found nothing."""

def why() -> str | None:
    """Nothing: what a look found is in the list, and `ASKING` says the rest."""

def request(look: Callable[[int], tuple[tuple[str, str, int], ...]] | None = None) -> None:
    """Look for sessions for `LOOK_MS` and list each one that answers."""

def changes() -> int:
    """A count that moves whenever the sessions listed do."""

def recall(name: str) -> bool:
    """List *name*, chosen before a restart, to join by its name. Returns True."""

def available() -> tuple[PortInfo, ...]:
    """``PortInfo`` for each session found or joined, both ways round."""

def open_port(info: PortInfo) -> PortIn | PortOut:
    """Join the session (once for both directions) and return one direction of it."""

def service() -> None:
    """Keep each joined session answering while nothing reads it."""

def forget() -> None:
    """Leave every session and forget what was found, as a restart would."""
