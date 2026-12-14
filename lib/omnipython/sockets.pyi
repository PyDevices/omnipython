# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Open and read sockets the same way on MicroPython, CircuitPython and CPython."""

from typing import Any

def pool() -> Any:
    """The ``socket`` module, or a ``socketpool.SocketPool`` on CircuitPython's Wi-Fi."""

def again(e: OSError) -> bool:
    """True when a non-blocking socket reports that it would block."""

def accept(listener: Any) -> tuple[Any, Any] | None:
    """Accept a client and its address or return None."""

def recv(sock: Any, n: int) -> bytes:
    """Read up to *n* bytes from *sock*, on sockets with ``recv`` or only ``recv_into``."""

def sendall(sock: Any, data: Any) -> None:
    """Send all of *data* on *sock*, on sockets with ``sendall``, ``write`` or only ``send``."""

def reader(sock: Any) -> Any:
    """Something to call ``readline()`` and ``read(size)`` on for *sock*."""
