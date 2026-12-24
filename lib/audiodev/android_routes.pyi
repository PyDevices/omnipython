# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""List a phone's sound routes as endpointkit endpoints, for ``audio.out`` and ``audio.in``."""

from typing import Any

import endpointkit

RESCAN_MS: int

class Routes(endpointkit.Provider):
    """The phone's playback or capture routes."""

    capture: bool
    rescan_ms: int
    def __init__(self, capture: bool = False, manager: Any = None, rescan_ms: int = ...) -> None: ...
    def scan(self) -> list[endpointkit.Endpoint]: ...
    def poll(self) -> list[endpointkit.Endpoint] | None: ...
    def apply(self, endpoint: endpointkit.Endpoint, chosen: bool) -> None: ...

def register(registry: endpointkit.Registry | None = None) -> tuple[Routes, Routes]:
    """Register the phone's outputs and inputs; returns ``(outputs, inputs)``."""
