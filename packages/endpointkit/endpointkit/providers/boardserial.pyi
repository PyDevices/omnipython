# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""A board's serial ports as endpointkit ``serial`` endpoints: its UARTs, Bluetooth and Bluetooth LE."""

from types import TracebackType
from typing import Any

import endpointkit
from typing_extensions import Self

KIND: str
UART_ROLES: tuple[str, ...]
LABELS: dict[str, str]

class Port:
    """One open serial link. Nothing blocks: `read` hands out what has arrived."""

    name: str
    closed: bool
    def __init__(self, name: str) -> None: ...
    def is_open(self) -> bool:
        """True while a device is there to talk to."""
    def any(self) -> int:
        """How many bytes are waiting."""
    def read(self, nbytes: int | None = None) -> bytes | None:
        """What has arrived, up to *nbytes*, as ``bytes``; None when nothing has."""
    def readinto(self, buf: bytearray | memoryview, nbytes: int | None = None) -> int | None:
        """Read into *buf*; how many bytes, or None when nothing has arrived."""
    def write(self, buf: bytes | bytearray | memoryview) -> int | None:
        """Send *buf*; its length, or None while no device is connected."""
    def close(self) -> None:
        """Let go of the link."""
    def deinit(self) -> None: ...
    def __enter__(self) -> Self: ...
    def __exit__(self, exc_type: type[BaseException] | None, exc: BaseException | None,
                 tb: TracebackType | None) -> None: ...

class UartPort(Port):
    """A board's UART, set up by its board config's role."""

    device: Any
    def __init__(self, name: str, device: Any) -> None: ...

def uart_roles(peripherals: Any) -> list[str]:
    """The roles of *peripherals* that are UARTs, in name order."""

def uart_label(role: str) -> str:
    """What a picker calls a UART role."""

class Uarts(endpointkit.Provider):
    """The UARTs a board config names, under ``serial``."""

    peripherals: Any
    def __init__(self, peripherals: Any) -> None: ...
    def open(self, endpoint: endpointkit.Endpoint, baudrate: int | None = None) -> UartPort:
        """Set up the UART behind *endpoint* through its role, as a `UartPort`."""

class BtPort(Port):
    """The board's Bluetooth serial port, through a ``btclassic.Serial``."""

    serial: Any
    def __init__(self, name: str, serial: Any) -> None: ...

class BtSerial(endpointkit.Provider):
    """The Bluetooth serial port (SPP) the board serves, under ``serial``."""

    bc: Any
    service: str
    serial: Any
    def __init__(self, module: Any = None, service: str = ...) -> None: ...
    def open(self, endpoint: endpointkit.Endpoint, baudrate: int | None = None) -> BtPort:
        """The port as a `BtPort`."""

class NusPort(Port):
    """The board's Nordic UART link, served by `BleSerial`."""

    provider: BleSerial
    def __init__(self, name: str, provider: BleSerial) -> None: ...

class BleSerial(endpointkit.Provider):
    """The Nordic UART Service the board serves over Bluetooth LE, under ``serial``."""

    advertised: str | None
    link: Any
    def __init__(self, ble: Any = None, name: str | None = None) -> None: ...
    def ble(self) -> Any: ...
    def connected(self) -> bool:
        """True while a central is connected."""
    def send(self, data: bytes) -> None:
        """Queue *data* for the connected central, in order."""
    def open(self, endpoint: endpointkit.Endpoint, baudrate: int | None = None) -> NusPort:
        """The link as a `NusPort`."""

def classic_available() -> bool:
    """Whether this firmware can serve a Bluetooth serial port."""

def ble_available() -> bool:
    """Whether this board can serve the Nordic UART Service."""

def available(peripherals: Any = None) -> bool:
    """Whether `register` has anything to list here."""

def register(registry: endpointkit.Registry | None = None, peripherals: Any = None,
             classic: BtSerial | bool | None = None, ble: BleSerial | bool | None = None) -> list[endpointkit.Provider]:
    """Add the ``serial`` kind if it's new, and register the providers this board has, once; returns them."""

def unregister(registry: endpointkit.Registry | None = None) -> None:
    """Remove the providers `register` made, letting each link go."""

def open(endpoint: endpointkit.Endpoint, baudrate: int | None = None) -> Port:
    """Open a chosen ``serial`` endpoint of this board's as a `Port`."""
