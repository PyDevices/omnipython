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

def register(registry: endpointkit.Registry | None = None, bt: Any = None,
             hid: Callable[..., Any] | None = None) -> list[BtDeviceProvider]:
    """Register the board's Bluetooth keyboard, mouse and gamepad."""

def device(kind: str) -> Any:
    """The running ``btclassic.HIDDevice`` chosen under *kind*, or None."""
