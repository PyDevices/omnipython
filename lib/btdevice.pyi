# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Make the board a Bluetooth keyboard, mouse or gamepad to a computer or phone, from a picker."""

from collections.abc import Callable
from typing import Any

import endpointkit

DESCRIPTORS: dict[str, str]
LABEL: str

class BtDeviceProvider(endpointkit.Provider):
    """The board as one kind of Bluetooth HID device."""

    bt: Any
    hid: Any
    def __init__(self, kind: str, bt: Any, hid: Callable[..., Any] | None = None) -> None: ...
    def scan(self) -> list[endpointkit.Endpoint]: ...
    def poll(self) -> list[endpointkit.Endpoint] | None: ...
    def apply(self, endpoint: endpointkit.Endpoint, chosen: bool) -> None: ...
    def stop(self) -> None: ...

class BleHid:
    """The one ``bledev.hid.Peripheral`` the three Bluetooth LE kinds share."""

    make: Callable[..., Any] | None
    peripheral: Any
    kinds: set[str]
    error: str | None
    def __init__(self, ble: Any = None, peripheral: Callable[..., Any] | None = None) -> None: ...
    def ble(self) -> Any: ...
    def connected(self) -> bool: ...
    def start(self, kind: str) -> None: ...
    def release(self, kind: str) -> None: ...
    def step(self) -> None:
        """Advertise again if no host is connected, and run asyncio's ready tasks once."""
    def close(self) -> None: ...

class BleDeviceProvider(endpointkit.Provider):
    """The board as one kind of Bluetooth LE HID device, sharing a `BleHid`."""

    shared: BleHid
    chosen: bool
    @property
    def hid(self) -> Any: ...
    def __init__(self, kind: str, hid: BleHid) -> None: ...
    def scan(self) -> list[endpointkit.Endpoint]: ...
    def poll(self) -> list[endpointkit.Endpoint] | None: ...
    def apply(self, endpoint: endpointkit.Endpoint, chosen: bool) -> None: ...
    def stop(self) -> None: ...

def ble_possible() -> bool:
    """True when this board can be a Bluetooth LE keyboard, mouse and gamepad."""

def register(registry: endpointkit.Registry | None = None, bt: Any = None,
             hid: Callable[..., Any] | None = None, ble: Any = None,
             peripheral: Callable[..., Any] | None = None) -> list[BtDeviceProvider] | list[BleDeviceProvider]:
    """Register the board's Bluetooth keyboard, mouse and gamepad."""

def device(kind: str) -> Any:
    """The running device chosen under *kind*, or None."""

def step() -> None:
    """Run Bluetooth LE's ready tasks once, and advertise again if the host left."""

def ble_in_use() -> bool:
    """True while the board is a Bluetooth LE keyboard, mouse or gamepad."""
