# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""`canio` for MicroPython: CircuitPython's CAN bus API on `machine.CAN`."""

from typing import Iterator, Optional, Sequence, Union

class BusState:
    """The state of the CAN bus, as in CircuitPython's `canio.BusState`."""

    ERROR_ACTIVE: BusState
    ERROR_WARNING: BusState
    ERROR_PASSIVE: BusState
    BUS_OFF: BusState

class Message:
    """A CAN data frame."""

    id: int
    extended: bool
    data: bytes
    def __init__(self, id: int, data: bytes, extended: bool = False) -> None: ...

class RemoteTransmissionRequest:
    """A CAN remote frame: a request for `length` bytes sent under `id`."""

    id: int
    extended: bool
    length: int
    def __init__(self, id: int, length: int, extended: bool = False) -> None: ...

class Match:
    """An identifier filter for `CAN.listen`."""

    def __init__(self, id: int, mask: Optional[int] = None, extended: bool = False) -> None: ...
    @property
    def id(self) -> int: ...
    @property
    def mask(self) -> int: ...
    @property
    def extended(self) -> bool: ...

class Listener:
    """Receives the frames that match a list of `Match` objects. Make one with `CAN.listen`."""

    timeout: float
    def receive(self) -> Optional[Union[RemoteTransmissionRequest, Message]]: ...
    def in_waiting(self) -> int: ...
    def __iter__(self) -> Listener: ...
    def __next__(self) -> Union[RemoteTransmissionRequest, Message]: ...
    def deinit(self) -> None: ...
    def __enter__(self) -> Listener: ...
    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None: ...

class CAN:
    """A CAN bus controller. `tx` and `rx` are GPIO numbers on ESP32 and None on a port with fixed pins."""

    auto_restart: bool
    def __init__(
        self,
        tx: Optional[int],
        rx: Optional[int],
        *,
        baudrate: int = 250000,
        loopback: bool = False,
        silent: bool = False,
        auto_restart: bool = False,
        controller: int = 1,
    ) -> None: ...
    @property
    def baudrate(self) -> int: ...
    @property
    def loopback(self) -> bool: ...
    @property
    def silent(self) -> bool: ...
    @property
    def transmit_error_count(self) -> int: ...
    @property
    def receive_error_count(self) -> int: ...
    @property
    def state(self) -> BusState: ...
    def restart(self) -> None: ...
    def listen(self, matches: Optional[Sequence[Match]] = None, *, timeout: float = 10) -> Listener: ...
    def send(self, message: Union[RemoteTransmissionRequest, Message]) -> None: ...
    def deinit(self) -> None: ...
    def __enter__(self) -> CAN: ...
    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None: ...
