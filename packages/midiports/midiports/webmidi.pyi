# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""MIDI ports in a browser, over Web MIDI."""

from typing import Any

from . import PortIn, PortInfo, PortOut

PENDING_LIMIT: int
PAGE_LIMIT: int

def ports(access: Any, name: str = "", ring: int = 1024) -> tuple[PortIn, PortOut]:
    """``(midi_in, midi_out)`` over a ``MIDIAccess`` you already hold."""

async def open(name: str = "", sysex: bool = False, ring: int = 1024) -> tuple[PortIn, PortOut]:
    """Ask the browser for MIDI, then ``ports()`` on it."""

def page_in(name: str = "") -> PortIn:
    """An input over every matching port, for MicroPython's WebAssembly port."""

def page_out(name: str = "") -> PortOut:
    """An output to the first matching port, for MicroPython's WebAssembly port."""

STAMP_LIMIT: int

def state() -> str:
    """Where the page stands with Web MIDI: idle, asking, granted, denied or unsupported."""

def why() -> str | None:
    """Why there are no ports, in a sentence, or ``None``."""

def request() -> None:
    """Ask the browser for MIDI, in the background."""

def changes() -> int:
    """A count that moves whenever the permission or a port's state changes."""

SYNTH_NAMES: tuple[str, ...]

def silent_name(name: str) -> bool:
    """Whether a port's name is one that makes no sound, such as Linux's Midi Through."""

def synth_name(name: str) -> bool:
    """Whether a port's name is the computer's own General MIDI synth."""

def host() -> str:
    """The computer's kind: windows, mac, linux, ios, android or other."""

def no_output() -> str:
    """How to add a synth or a virtual MIDI port on this computer."""

def available() -> tuple[PortInfo, ...]:
    """Every connected port the page may use, both directions."""

def open_port(info: PortInfo) -> PortIn | PortOut:
    """Open one of `available`'s ports."""

def relay_ports(port: Any, ring: int = 1024) -> tuple[PortIn, PortOut]:
    """``(midi_in, midi_out)`` over a ``MessagePort`` the page relays MIDI on."""
