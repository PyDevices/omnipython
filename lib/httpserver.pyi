# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Serve every page a board offers from one port, each under its own path."""

from typing import Any, Callable

PORT: int
MAX_HEADER: int
MAX_BODY: int
TIMEOUT_MS: int
POLL_MS: int
TEXT: int
BINARY: int
CLOSE: int
PING: int
PONG: int
MJPEG_HEAD: bytes

def again(e: OSError) -> bool:
    """True when *e* only means nothing is waiting."""

def unquote(text: str) -> str:
    """*text* with ``+`` and ``%XX`` decoded."""

def parse_query(text: str | bytes) -> dict[str, str]:
    """``{name: value}`` from a query string or a form body."""

def response(status: int = 200, body: bytes | str = b"", type: str | None = "text/html; charset=utf-8", headers: dict[str, str] | None = None) -> bytes:
    """A whole HTTP reply as bytes, closing the connection after it."""

def mjpeg_part(n: int) -> bytes:
    """The head of one Motion JPEG frame of *n* bytes."""

def ws_accept(key: str | bytes) -> bytes:
    """The ``Sec-WebSocket-Accept`` answer to a ``Sec-WebSocket-Key``."""

def ws_header(n: int, opcode: int = 2) -> bytes:
    """The head of one unmasked WebSocket message of *n* bytes."""

def ws_parse(buf: bytes, limit: int = 65535) -> tuple[int, bytes, int] | None | bool:
    """The next WebSocket message at the start of *buf*."""

class Connection:
    """A connection a service took from the server."""

    sock: Any
    inbuf: bytes
    out: bytes
    closed: bool
    def __init__(self, sock: Any, inbuf: bytes = b"") -> None: ...
    def send(self, data: bytes) -> bool:
        """Queue *data* and send what the socket takes now."""
    def flush(self) -> bool:
        """Send what the socket takes."""
    def fill(self, n: int = 1024) -> bool:
        """Read what has arrived into ``inbuf``."""
    def close(self) -> None:
        """Close the socket."""

class WebSocket(Connection):
    """A browser's WebSocket."""

    limit: int
    def __init__(self, sock: Any, inbuf: bytes = b"", limit: int = 4096) -> None: ...
    def send(self, payload: bytes | str, opcode: int | None = None) -> bool:  # type: ignore[override]
        """Send one message."""
    def recv(self) -> tuple[int, bytes] | None:
        """The next message, or None when none is waiting."""

class Request:
    """One request, handed to the service whose path matched."""

    method: str
    path: str
    subpath: str
    query: str
    headers: dict[str, str]
    body: bytes
    peer: Any
    answered: bool
    def __init__(self, server: Server, conn: Connection, method: str, target: str, headers: dict[str, str], body: bytes, peer: Any) -> None: ...
    def args(self) -> dict[str, str]:
        """The query's names and values, decoded."""
    def form(self) -> dict[str, str]:
        """A posted form's names and values, decoded."""
    @property
    def host(self) -> str | None:
        """The address the browser used for this board."""
    def reply(self, body: bytes | str = b"", status: int = 200, type: str | None = "text/html; charset=utf-8", headers: dict[str, str] | None = None) -> None:
        """Answer and close the connection once it's sent."""
    def authorize(self, password: str | None, *, allow_open: bool = False) -> bool:
        """Check the board password and send a 401 response on refusal."""
    def redirect(self, location: str, status: int = 303) -> None:
        """Send the browser to *location*."""
    def take(self) -> Connection:
        """Keep the connection."""
    def websocket(self, limit: int = 4096) -> WebSocket | None:
        """Accept a browser's WebSocket and keep it."""

class Route:
    """A service's path on the server."""

    def __init__(self, server: Server, path: str, handler: Callable[[Request], None], title: str | None, max_body: int) -> None: ...

    path: str
    title: str | None
    max_body: int
    @property
    def url(self) -> str:
        """The service's page on this board."""
    def remove(self) -> None:
        """Stop answering on this path.

        The server stops when no routes, captive handler or announcement remain.
        """

class Server:
    """The board's one web server."""

    port: int
    routes: list[Route]
    def __init__(self, port: int = 80, bind: str = "0.0.0.0") -> None: ...
    def url(self, path: str = "/") -> str:
        """``http://<address>[:port]<path>`` on this board."""
    def add(self, path: str, handler: Callable[[Request], None], title: str | None = None, max_body: int = 8192) -> Route: ...
    def captive(self, handler: Callable[[Request], None] | None) -> None:
        """Handle requests that match no route, including requests to ``/``."""
    def poll(self, _timer: Any = None) -> None:
        """Accept connections, read requests and send replies."""
    def close(self) -> None:
        """Stop serving."""

def start(port: int | None = None, bind: str = "0.0.0.0") -> Server:
    """Start the board's web server, or return it if it's running."""

def server() -> Server | None:
    """The board's web server, or None while nothing is served."""

def route(path: str, handler: Callable[[Request], None], title: str | None = None, *, max_body: int = 8192) -> Route:
    """Answer requests under *path* with *handler*."""

def announce(name: str | None = None) -> Any:
    """Put the board in computers' Network folder, opening the list at ``/``."""
