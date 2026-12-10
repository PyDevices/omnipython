# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""A phone's Bluetooth tethering as an endpointkit ``net`` endpoint, so a picker can move the board's traffic onto it."""

from collections.abc import Callable
from typing import Any

import endpointkit

class BtNet(endpointkit.Provider):
    """The phones the board is paired with, each a tethering to join."""

    bt: Any
    tether: Any
    chosen: bytes | None
    def __init__(self, bt: Any, tether: Callable[[Any], Any] | None = None) -> None: ...
    def scan(self) -> list[endpointkit.Endpoint]: ...
    def poll(self) -> list[endpointkit.Endpoint] | None: ...
    def apply(self, endpoint: endpointkit.Endpoint, chosen: bool) -> None: ...
    def stop(self) -> None: ...

def register(registry: endpointkit.Registry | None = None, bt: Any = None) -> BtNet:
    """Register the paired phones' tethering under ``net``."""
