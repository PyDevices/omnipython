# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Open and read sockets the same way on MicroPython, CircuitPython and CPython.

MicroPython and CPython have a ``socket`` module. CircuitPython has none: its
sockets come from a ``socketpool.SocketPool`` made on the Wi-Fi radio, which
carries the same ``socket()``, ``getaddrinfo()`` and constants. `pool` gives
whichever this port has, so one line opens a socket on all three::

    from omnipython import sockets

    pool = sockets.pool()
    s = pool.socket(pool.AF_INET, pool.SOCK_STREAM)
    s.connect(pool.getaddrinfo("example.com", 80)[0][-1])

CircuitPython's sockets also have no ``recv``, only ``recv_into``; `recv`
reads either way, and `sendall` sends either way. They have no ``readline`` or ``read`` either, which an HTTP
reply wants; `reader` gives a socket something to read lines and pieces from
on every port.
"""

try:
    import socket as _socket
except ImportError:  # CircuitPython names it socketpool
    _socket = None

try:
    import errno as _errno
except ImportError:
    _errno = None

# EAGAIN, EINPROGRESS, BSD's EWOULDBLOCK, and the Winsock equivalents.
_AGAIN = (11, 115, 35, 10035, 10036)

_ACCEPT_ABORTED = (
    getattr(_errno, "ECONNABORTED", 103),
    getattr(_errno, "ECONNRESET", 104),
    getattr(_errno, "ENOTCONN", 107),
    getattr(_errno, "EPROTO", 71),
    113, 128,  # ESP32 lwIP uses newlib's ECONNABORTED and ENOTCONN.
    10053, 10054, 10057,  # Winsock's ECONNABORTED, ECONNRESET and ENOTCONN.
)

_pool_cache = []


def pool():
    """Where sockets come from on this port.

    Returns:
        The ``socket`` module on MicroPython and CPython, or one shared
        ``socketpool.SocketPool`` on CircuitPython's Wi-Fi radio.

    Raises:
        ImportError: the port has neither ``socket`` nor ``socketpool`` and
            ``wifi``, so it has no network to open a socket on.
    """
    if _socket is not None:
        return _socket
    if not _pool_cache:
        try:
            import socketpool
            import wifi
        except ImportError:
            raise ImportError("no sockets here: this port has no socket module, and no socketpool and wifi to make one") from None
        _pool_cache.append(socketpool.SocketPool(wifi.radio))
    return _pool_cache[0]


def recv(sock, n):
    """Read up to *n* bytes from *sock*, on sockets with ``recv`` or only ``recv_into``.

    Args:
        sock: a socket from `pool`.
        n: the most bytes to read.

    Returns:
        The bytes read; empty when the other side has closed.
    """
    if hasattr(sock, "recv"):
        return sock.recv(n)
    buf = bytearray(n)
    got = sock.recv_into(buf, n)
    return bytes(buf[:got])


def _again(e):
    """True when *e*, an ``OSError`` from a non-blocking socket, only means nothing is waiting."""
    return bool(e.args) and e.args[0] in _AGAIN


def _accept(listener):
    """Accept from a non-blocking listener.

    Return the client socket and address, or None if none is ready or the
    queued client disconnected. Errors such as EBADF and EINVAL still raise.
    """
    try:
        return listener.accept()
    except OSError as e:
        if _again(e) or (e.args and e.args[0] in _ACCEPT_ABORTED):
            return None
        raise


def sendall(sock, data):
    """Send all of *data* on *sock*, on sockets with ``sendall``, ``write`` or only ``send``.

    Args:
        sock: a socket from `pool`, or one wrapped for TLS.
        data: bytes or a buffer.
    """
    if hasattr(sock, "sendall"):
        sock.sendall(data)
        return
    if hasattr(sock, "write"):
        sock.write(data)
        return
    data = memoryview(data)
    while data:
        data = data[sock.send(data) :]


class _Reader:
    """Lines and pieces from a socket that only has ``recv_into``."""

    def __init__(self, sock):
        self._sock = sock
        self._buf = b""
        self._chunk = bytearray(1024)

    def _fill(self):
        got = self._sock.recv_into(self._chunk)
        if got:
            self._buf += bytes(self._chunk[:got])
        return got

    def readline(self):
        while b"\n" not in self._buf:
            if not self._fill():
                break
        end = self._buf.find(b"\n") + 1 or len(self._buf)
        line, self._buf = self._buf[:end], self._buf[end:]
        return line

    def read(self, size=-1):
        if size is None or size < 0:
            while self._fill():
                pass
            size = len(self._buf)
        elif not self._buf:
            self._fill()
        data, self._buf = self._buf[:size], self._buf[size:]
        return data

    def close(self):
        pass  # the socket closes on its own


def reader(sock):
    """Something to call ``readline()`` and ``read(size)`` on for *sock*.

    A desktop socket's file, a board socket itself where it reads that way
    (MicroPython's), or a small buffer over ``recv_into`` (CircuitPython's).
    Close the socket as well when done.

    Args:
        sock: a socket from `pool`, or one wrapped for TLS.

    Returns:
        An object with ``readline``, ``read`` and ``close``.
    """
    if hasattr(sock, "makefile"):
        return sock.makefile("rb")
    if hasattr(sock, "readline"):
        return sock
    return _Reader(sock)
