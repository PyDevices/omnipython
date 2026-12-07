# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Send and hear LoRa packets, with the board's radio as an endpointkit ``lora.radio`` endpoint."""

from types import ModuleType, TracebackType
from typing import Any

import endpointkit
from typing_extensions import Self

KIND: str
ROLE: str
board_peripherals: ModuleType | None

class Radio:
    """One open LoRa radio, powered until `close`."""

    device: Any
    closed: bool
    def __init__(self, device: Any, release: Any = None) -> None: ...
    def send(self, data: bytes | bytearray | memoryview) -> int:
        """Transmit `data` (1 to 255 bytes) and wait until it's out; the milliseconds on the air."""
    def recv(self, timeout_ms: int = 0) -> tuple[bytes, float, float] | None:
        """Listen up to `timeout_ms` for a packet: `(payload, rssi_dbm, snr_db)`, or None."""
    def channel_active(self) -> bool:
        """True when another radio's preamble is on the air here."""
    def close(self) -> None:
        """Switch the radio off, where the board can."""
    deinit = close
    def __enter__(self) -> Self: ...
    def __exit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None: ...

class LoraRadios(endpointkit.Provider):
    """The board's LoRa radio under ``lora.radio``: one endpoint, ``lora:radio``."""

    peripherals: Any
    def __init__(self, peripherals: Any) -> None: ...
    def open(
        self, endpoint: endpointkit.Endpoint, mhz: float, sf: int = 9, bw_khz: int | float = 125, power_dbm: int = 10
    ) -> Radio:
        """Power the radio, tune it to `mhz` and give it as a `Radio`."""

def register(registry: endpointkit.Registry | None = None, peripherals: Any = None) -> LoraRadios:
    """Make the ``lora.radio`` kind known and register this board's radio once."""

def open_radio(mhz: float, registry: endpointkit.Registry | None = None, **settings: Any) -> Radio:
    """Open the chosen LoRa radio at `mhz`."""
