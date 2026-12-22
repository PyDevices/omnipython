# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""A board's own MIDI links as endpointkit endpoints, the way a computer's ports are."""

from typing import Any, Callable

from endpointkit import Registry

from . import PortIn, PortInfo, PortOut

USB_LABEL: str
BLE_LABEL: str
UART_LABEL: str
RTP_LABEL: str
UART_ROLE: str
USB_KEY: str
DEVICE: dict[str, str]
HOSTS: tuple[str, ...]

class Link:
    """One of the board's MIDI links, as a backend `midiports.endpoints.HostMidi` lists."""

    LOCAL_IDS: bool
    CAPS: dict[str, Any] | None
    REMEMBER: bool
    label: str
    link: tuple[PortIn, PortOut] | None
    users: int
    def __init__(
        self,
        name: str,
        label: str,
        opener: Callable[[], tuple[Any, Any]],
        closer: Callable[[tuple[Any, Any]], None],
        caps: dict[str, Any] | None = None,
        pump: bool = False,
    ) -> None: ...
    def available(self) -> tuple[PortInfo, PortInfo]: ...
    def open_port(self, info: PortInfo) -> PortIn | PortOut: ...
    def let_go(self) -> None: ...
    def service(self) -> None: ...

def links(registry: Registry | None = None) -> list[Any]:
    """Every MIDI link this board can open, as backends: USB, then Bluetooth, then a MIDI socket, then RTP-MIDI, then the Bluetooth MIDI devices nearby."""
