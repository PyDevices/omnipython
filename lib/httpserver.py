# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Serve every page a board offers from one port, each under its own path.

A board runs one web server, on port 80 by default. Each service registers the
path it answers under, and a browser needs only the board's address::

    import httpserver

    def hello(req):
        req.reply("<h1>Hello</h1>")

    httpserver.route("/hello", hello, title="Hello")

Now ``http://<the board's address>/hello/`` says hello, and
``http://<the board's address>/`` lists every service that gave a title
(or opens the one there is).
The first `route` starts the server; it runs on a ``multimer.every`` timer,
so the app keeps running while it answers, from a poll loop or under
``asyncio`` alike.

The server reads each request (the request line, the headers and a short
body, within `MAX_HEADER` bytes and `TIMEOUT_MS`) and hands it to the service
whose path is the longest match. The service answers with `Request.reply`,
or keeps the connection for as long as it likes with `Request.take` (a
stream) or `Request.websocket`, and then reads and writes it on its own
timer. Nothing here blocks.

`announce` puts the board in computers' Network folder once, pointing at
the list at ``/``, instead of each service announcing itself. That's
`boardssdp`.

The pieces a server needs are here for any service to share: query and form
decoding (`parse_query`), the WebSocket handshake and framing (`WebSocket`,
`ws_header`, `ws_parse`), and Motion JPEG parts (`MJPEG_HEAD`, `mjpeg_part`).

Runs on MicroPython, CircuitPython and CPython. On a computer, port 80
usually needs an administrator: `start` takes another port first.
"""

import binascii
import hashlib

try:
    import errno as _errno
except ImportError:  # Some ports omit errno.
    _errno = None

from multimer import every, ticks_diff, ticks_ms
import netsockets
from netsockets import _again as again

#: The first port `start` tries when no port is given.
PORT = 80
_FALLBACK_PORT = 8080
# Include lwIP, newlib and Winsock codes for ports with a partial errno module.
_ADDR_IN_USE = (getattr(_errno, "EADDRINUSE", 98), 98, 112, 10048)
#: The most bytes of request line and headers the server reads.
MAX_HEADER = 4096
#: The most bytes of body the server reads for a service, unless its `route` says more.
MAX_BODY = 8192
#: How long, in milliseconds, a browser has to send its request, and to take the reply.
TIMEOUT_MS = 5000
#: How often, in milliseconds, the server works on the requests it holds. Where
#: the network stack can say when a browser connects, as it can on MicroPython
#: boards, the server sleeps while it holds none; elsewhere it looks this often.
POLL_MS = 20

#: WebSocket opcodes.
TEXT = 1
BINARY = 2
CLOSE = 8
PING = 9
PONG = 10

#: What starts a Motion JPEG reply: send it, then one `mjpeg_part` per frame.
MJPEG_HEAD = (
    b"HTTP/1.1 200 OK\r\nContent-Type: multipart/x-mixed-replace; boundary=frame\r\n"
    b"Cache-Control: no-cache\r\nConnection: close\r\n\r\n"
)

_WS_GUID = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
_REASONS = {
    101: "Switching Protocols",
    200: "OK",
    204: "No Content",
    301: "Moved Permanently",
    302: "Found",
    303: "See Other",
    400: "Bad Request",
    401: "Unauthorized",
    403: "Forbidden",
    404: "Not Found",
    405: "Method Not Allowed",
    413: "Content Too Large",
    500: "Internal Server Error",
    501: "Not Implemented",
    503: "Service Unavailable",
}


# -- decoding ----------------------------------------------------------------


def unquote(text):
    """*text* with ``+`` and ``%XX`` decoded, as a form or a query sends them."""
    if "%" not in text and "+" not in text:
        return text
    raw = text.replace("+", " ").encode()
    out = bytearray()
    i = 0
    n = len(raw)
    while i < n:
        c = raw[i]
        if c == 0x25 and i + 2 < n:
            try:
                out.append(int(raw[i + 1 : i + 3], 16))
                i += 3
                continue
            except ValueError:
                pass
        out.append(c)
        i += 1
    return out.decode()


def parse_query(text):
    """``{name: value}`` from a query string or a form body (``a=1&b=two``).

    Args:
        text (str or bytes): What follows the ``?``, or the body of a form
            sent as ``application/x-www-form-urlencoded``.

    Returns:
        dict: Each name with its last value, both decoded.
    """
    if isinstance(text, (bytes, bytearray, memoryview)):
        text = bytes(text).decode()
    out = {}
    for pair in text.split("&"):
        if not pair:
            continue
        k, _, v = pair.partition("=")
        out[unquote(k)] = unquote(v)
    return out


def response(status=200, body=b"", type="text/html; charset=utf-8", headers=None):
    """A whole HTTP reply as bytes, closing the connection after it.

    Args:
        status (int): The status code. Default 200.
        body (bytes or str): What follows the headers.
        type (str): Its ``Content-Type``; None leaves the header out.
        headers (dict): More headers, such as ``{"Location": "/"}``.
    """
    if isinstance(body, str):
        body = body.encode()
    lines = ["HTTP/1.1 %d %s\r\n" % (status, _REASONS.get(status, "OK"))]
    if type and status not in (101, 204):
        lines.append("Content-Type: %s\r\n" % type)
    if headers:
        for k, v in headers.items():
            lines.append("%s: %s\r\n" % (k, v))
    lines.append("Content-Length: %d\r\nConnection: close\r\n\r\n" % len(body))
    return "".join(lines).encode() + body


def mjpeg_part(n):
    """The head of one Motion JPEG frame of *n* bytes; send the JPEG after it.

    The CRLF in front ends the part before, so the first frame after
    `MJPEG_HEAD` starts with one too.
    """
    return ("\r\n--frame\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n" % n).encode()


# -- WebSocket framing -------------------------------------------------------


def _sha1(data):
    sha1 = getattr(hashlib, "sha1", None)
    if sha1 is not None:
        return sha1(data).digest()
    try:
        return hashlib.new("sha1", data).digest()
    except (AttributeError, ValueError):
        # Some CircuitPython builds only expose SHA-256 in hashlib.
        from adafruit_hashlib import new

        return new("sha1", data).digest()


def ws_accept(key):
    """The ``Sec-WebSocket-Accept`` answer to a browser's ``Sec-WebSocket-Key``, as bytes."""
    if isinstance(key, str):
        key = key.encode()
    return binascii.b2a_base64(_sha1(key + _WS_GUID)).strip()


def ws_header(n, opcode=BINARY):
    """The head of one unmasked WebSocket message of *n* bytes: at most 10 bytes.

    A server that packs its payload in place leaves room for it in front,
    as ``displaydev.httpdisplay`` does with every update.
    """
    if n < 126:
        return bytes((0x80 | opcode, n))
    if n < 65536:
        return bytes((0x80 | opcode, 126, n >> 8, n & 0xFF))
    return bytes((0x80 | opcode, 127, 0, 0, 0, 0, (n >> 24) & 0xFF, (n >> 16) & 0xFF, (n >> 8) & 0xFF, n & 0xFF))


def ws_parse(buf, limit=65535):
    """The next WebSocket message at the start of *buf*.

    Args:
        buf (bytes): What has arrived and isn't read yet.
        limit (int): The most bytes a message may carry.

    Returns:
        ``(opcode, payload, used)`` with the payload unmasked and *used* the
        bytes it took from *buf*; None while it is incomplete; False when it
        is bigger than *limit*.
    """
    if len(buf) < 2:
        return None
    opcode = buf[0] & 0x0F
    masked = buf[1] & 0x80
    n = buf[1] & 0x7F
    pos = 2
    if n == 126:
        if len(buf) < 4:
            return None
        n = (buf[2] << 8) | buf[3]
        pos = 4
    elif n == 127:
        if len(buf) < 10:
            return None
        n = 0
        for b in buf[2:10]:
            n = (n << 8) | b
        pos = 10
    if n > limit:
        return False
    mask = None
    if masked:
        if len(buf) < pos + 4:
            return None
        mask = buf[pos : pos + 4]
        pos += 4
    if len(buf) < pos + n:
        return None
    payload = bytearray(buf[pos : pos + n])
    if mask:
        for i in range(n):
            payload[i] ^= mask[i & 3]
    return opcode, bytes(payload), pos + n


# -- connections ---------------------------------------------------------------


class Connection:
    """A connection a service took from the server with `Request.take`.

    Nothing blocks: `send` queues what the socket won't take yet, and the
    service calls `flush` from its own timer until it's out.

    Attributes:
        sock: The socket, non-blocking.
        inbuf (bytes): What arrived and the service hasn't used yet; it
            starts with whatever came after the request.
        out (bytes): What waits to be sent.
        closed (bool): True once the connection is gone.
    """

    def __init__(self, sock, inbuf=b""):
        self.sock = sock
        self.inbuf = inbuf
        self.out = b""
        self.closed = False

    def send(self, data):
        """Queue *data* and send what the socket takes now. False once the connection is gone."""
        if self.closed:
            return False
        self.out += data
        return self.flush()

    def flush(self):
        """Send what the socket takes. False once the connection is gone."""
        while self.out and not self.closed:
            try:
                n = self.sock.send(self.out)
            except OSError as e:
                if again(e):
                    return True
                self.close()
                return False
            if not n:
                return True
            self.out = self.out[n:]
        return not self.closed

    def fill(self, n=1024):
        """Read what has arrived into `inbuf`. False once the other side has closed."""
        if self.closed:
            return False
        try:
            data = netsockets.recv(self.sock, n)
        except OSError as e:
            if again(e):
                return True
            self.close()
            return False
        if not data:
            self.close()
            return False
        self.inbuf += data
        return True

    def close(self):
        """Close the socket."""
        if not self.closed:
            self.closed = True
            try:
                self.sock.close()
            except OSError:
                pass


class WebSocket(Connection):
    """A browser's WebSocket, from `Request.websocket`.

    The handshake is already queued in `out`; call `flush` (or `send`) and
    it goes. Messages from the browser come from `recv`, which answers pings
    itself and closes the connection when the browser does.

    Attributes:
        limit (int): The most bytes one message from the browser may carry;
            a bigger one closes the connection. Default 4096.
    """

    def __init__(self, sock, inbuf=b"", limit=4096):
        super().__init__(sock, inbuf)
        self.limit = limit

    def send(self, payload, opcode=None):
        """Send one message: text for ``str``, binary for bytes, unless *opcode* says."""
        if isinstance(payload, str):
            payload = payload.encode()
            opcode = opcode or TEXT
        return super().send(ws_header(len(payload), opcode or BINARY) + payload)

    def recv(self):
        """The next message as ``(opcode, payload)``, or None when none is waiting.

        Reads the socket first. Pings are answered and closes honoured here,
        so a service sees only `TEXT` and `BINARY` messages (and `PONG`).
        """
        while True:
            got = ws_parse(self.inbuf, self.limit)
            if got is None:
                if self.closed or not self.fill():
                    return None
                got = ws_parse(self.inbuf, self.limit)
                if got is None:
                    return None
            if got is False:
                self.close()
                return None
            opcode, payload, used = got
            self.inbuf = self.inbuf[used:]
            if opcode == CLOSE:
                super().send(ws_header(0, CLOSE))
                self.close()
                return None
            if opcode == PING:
                super().send(ws_header(len(payload), PONG) + payload)
                continue
            return opcode, payload


class Request:
    """One request, handed to a route or the captive handler.

    The service answers it with `reply` (or `redirect`), or keeps the
    connection with `take` or `websocket`. A service that does none of these
    leaves the browser a 500.

    Attributes:
        method (str): ``GET``, ``POST`` and so on.
        path (str): The whole path asked for, decoded, without the query.
        subpath (str): What follows the service's own path: ``/`` for its
            page, ``/ws`` and so on.
        query (str): What followed ``?``, still encoded; `args` decodes it.
        headers (dict): Each header, its name in lowercase.
        body (bytes): The body, whole, up to the route's limit.
        peer: The browser's address, as the socket gave it.
    """

    def __init__(self, server, conn, method, target, headers, body, peer):
        self._server = server
        self._conn = conn
        self.method = method
        path, _, self.query = target.partition("?")
        self.path = unquote(path) if "%" in path else path
        self.subpath = "/"
        self.headers = headers
        self.body = body
        self.peer = peer
        self.answered = False

    def args(self):
        """The query's names and values, decoded."""
        return parse_query(self.query)

    def form(self):
        """A posted form's names and values, decoded: the body's, else the query's."""
        return parse_query(self.body) if self.body else self.args()

    @property
    def host(self):
        """The address the browser used for this board, without the port, or None."""
        h = self.headers.get("host")
        return h.rsplit(":", 1)[0] if h and not h.endswith("]") else h

    def reply(self, body=b"", status=200, type="text/html; charset=utf-8", headers=None):
        """Answer with *body* and close the connection once it's sent. See `response`."""
        self._answer(response(status, body, type, headers))

    def authorize(self, password, *, allow_open=False):
        """Check the board password using HTTP Basic authentication.

        Args:
            password (str | None): The password to check. Any username is
                accepted. Use None or an empty string when no password is set.
            allow_open (bool): Allow access when no password is set.

        Returns:
            bool: True if you can continue handling the request. On refusal
                this sends a 401 response and returns False.
        """
        if password is not None and not isinstance(password, str):
            raise TypeError("password must be a string or None")
        if password:
            scheme, _, token = self.headers.get("authorization", "").partition(" ")
            if scheme.lower() == "basic":
                encoded = token.lstrip().encode()
                try:
                    pair = binascii.a2b_base64(encoded)
                except ValueError:
                    pair = b""
                # Some decoders silently discard characters outside Base64.
                if binascii.b2a_base64(pair).strip() == encoded:
                    _, colon, supplied = pair.partition(b":")
                    if colon and supplied == password.encode():
                        return True
        elif allow_open:
            return True

        self.reply(b"", 401, None, {"WWW-Authenticate": 'Basic realm="board", charset="UTF-8"'})
        return False

    def redirect(self, location, status=303):
        """Send the browser to *location*."""
        self._answer(response(status, b"", None, {"Location": location}))

    def _answer(self, data):
        if self.answered:
            raise RuntimeError("this request was answered already")
        self.answered = True
        self._server._send_and_close(self._conn, data)

    def take(self):
        """Keep the connection: the server forgets it, and it is the service's to read, write and close.

        Returns:
            Connection: Its `Connection.inbuf` holds whatever followed the
            request.
        """
        if self.answered:
            raise RuntimeError("this request was answered already")
        self.answered = True
        conn = self._conn
        self._server._forget(conn)
        return Connection(conn.sock, conn.inbuf)

    def websocket(self, limit=4096):
        """Accept a browser's WebSocket and keep it, or None when this request doesn't ask for one.

        Returns:
            WebSocket: With the handshake queued; it goes on the first
            `WebSocket.flush` or `WebSocket.send`.
        """
        key = self.headers.get("sec-websocket-key")
        if not key or "websocket" not in self.headers.get("upgrade", "").lower():
            return None
        conn = self.take()
        ws = WebSocket(conn.sock, conn.inbuf, limit)
        ws.out = (
            b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
            b"Connection: Upgrade\r\nSec-WebSocket-Accept: " + ws_accept(key) + b"\r\n\r\n"
        )
        return ws


# -- the server --------------------------------------------------------------


class _Pending:
    # A connection the server still holds: reading its request, or sending
    # a reply before closing.

    def __init__(self, sock, peer):
        sock.setblocking(False)
        self.sock = sock
        self.peer = peer
        self.inbuf = b""
        self.out = b""
        self.head = None  # (method, target, headers, body length) once read
        self.closing = False
        self.since = ticks_ms()

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


class Route:
    """A service's path on the server, from `route`. `remove` takes it off.

    Attributes:
        path (str): Its path, such as ``/display``.
        title (str): What the list at ``/`` calls it, or None to leave it out.
    """

    def __init__(self, server, path, handler, title, max_body):
        self._server = server
        self.path = path
        self.handler = handler
        self.title = title
        self.max_body = max_body

    @property
    def url(self):
        """The service's page on this board, as best the board knows its own address."""
        return self._server.url(self.path + "/")

    def remove(self):
        """Stop answering on this path.

        The server stops when no routes, captive handler or announcement remain.
        """
        if self._server is not None:
            self._server._remove(self)
            self._server = None


def _on_connect(pool, sock, callback):
    # MicroPython's lwIP ports call a listening socket's option 20 when a
    # connection arrives, the way webrepl hears its browser. Elsewhere the
    # option is missing or takes no function, and the server polls instead.
    import sys

    if sys.implementation.name != "micropython":
        return False
    try:
        sock.setsockopt(pool.SOL_SOCKET, 20, callback)
    except (OSError, TypeError, ValueError, AttributeError):
        return False
    return True


class Server:
    """The board's one web server. `start` and `route` make it; you don't need to.

    Attributes:
        port (int): The port it listens on.
        routes (list): Every `Route`, longest path first.
    """

    def __init__(self, port=PORT, bind="0.0.0.0"):
        pool = netsockets.pool()
        s = pool.socket(pool.AF_INET, pool.SOCK_STREAM)
        try:
            try:
                s.setsockopt(pool.SOL_SOCKET, pool.SO_REUSEADDR, 1)
            except (OSError, AttributeError):
                pass
            s.bind(pool.getaddrinfo(bind, port)[0][-1])
            s.listen(4)
            s.setblocking(False)
        except Exception:
            s.close()
            raise
        self._listener = s
        self.port = port
        self.routes = []
        self._captive = None
        self._waiting_for_handler = True
        self._pending = []
        self._entry = None
        self._timer = None
        # Where the stack calls back on a new connection, the timer runs only
        # while a request is held, so an idle server costs the board nothing.
        self._called = _on_connect(pool, s, self._wake)
        if not self._called:
            self._timer = every(POLL_MS, self.poll, name="webserver")

    def url(self, path="/"):
        """``http://<address>[:port]<path>`` on this board, as best it knows its own address."""
        try:
            from boardssdp import own_address

            address = own_address()
        except ImportError:
            address = None
        return "http://%s%s%s" % (address or "localhost", "" if self.port == 80 else ":%d" % self.port, path)

    def add(self, path, handler, title=None, max_body=MAX_BODY):
        path = "/" + path.strip("/")
        if path == "/":
            raise ValueError("the list of services is at /; give a service a path of its own")
        for r in self.routes:
            if r.path == path:
                raise ValueError("%s is served already" % path)
        route = Route(self, path, handler, title, max_body)
        self.routes.append(route)
        self.routes.sort(key=lambda r: -len(r.path))
        self._waiting_for_handler = False
        return route

    def captive(self, handler):
        """Handle requests that match no route, including requests to ``/``.

        Args:
            handler (callable | None): Called with a `Request` whose
                `Request.path` is the requested path. Pass None to restore
                the built-in index and 404 response.
        """
        if handler is not None and not callable(handler):
            raise TypeError("captive handler must be callable or None")
        self._captive = handler
        self._waiting_for_handler = False
        if handler is None and not self.routes and self._entry is None:
            self.close()

    def _temporary_captive(self, handler):
        previous = self._captive

        def release():
            if self._captive is handler:
                self.captive(previous)

        self.captive(handler)
        return release

    def _remove(self, route):
        if route in self.routes:
            self.routes.remove(route)
        if not self.routes and self._captive is None and self._entry is None:
            self.close()

    def _match(self, path):
        for r in self.routes:
            if path == r.path or path.startswith(r.path + "/"):
                return r
        return None

    # -- polling --

    def _wake(self, _sock=None):
        if self._listener is None:
            return
        self.poll()
        if self._timer is None and (self._pending or self._waiting_for_handler):
            self._timer = every(POLL_MS, self.poll, name="webserver")

    def _sleep(self):
        if self._called and self._timer is not None:
            self._timer.deinit()
            self._timer = None

    def poll(self, _timer=None):
        """Accept connections, read requests and send replies. The server's own timer calls this."""
        if self._listener is None or self._waiting_for_handler:
            # Let requests queue until the server has its first handler.
            return
        while True:
            accepted = netsockets._accept(self._listener)
            if accepted is None:
                break
            sock, peer = accepted
            self._pending.append(_Pending(sock, peer))
        if not self._pending:
            self._sleep()
            return
        now = ticks_ms()
        for conn in list(self._pending):
            if conn.closing:
                self._flush(conn)
            else:
                self._read(conn)
            if conn in self._pending and ticks_diff(now, conn.since) > TIMEOUT_MS:
                self._pending.remove(conn)
                conn.close()

    def _flush(self, conn):
        while conn.out:
            try:
                n = conn.sock.send(conn.out)
            except OSError as e:
                if again(e):
                    return
                n = -1
            if n is None or n <= 0:
                if n == -1:
                    conn.out = b""
                return
            conn.out = conn.out[n:]
        self._forget(conn)
        conn.close()

    def _send_and_close(self, conn, data):
        conn.out = data
        conn.closing = True
        conn.since = ticks_ms()
        self._flush(conn)

    def _forget(self, conn):
        if conn in self._pending:
            self._pending.remove(conn)

    def _read(self, conn):
        try:
            data = netsockets.recv(conn.sock, 1024)
        except OSError as e:
            if again(e):
                return
            data = b""
        if not data:
            self._forget(conn)
            conn.close()
            return
        conn.inbuf += data
        if conn.head is None:
            end = conn.inbuf.find(b"\r\n\r\n")
            if end < 0 and len(conn.inbuf) <= MAX_HEADER:
                return
            if end < 0 or end > MAX_HEADER:
                self._send_and_close(conn, response(400, b"request too long", "text/plain"))
                return
            try:
                lines = conn.inbuf[:end].decode().split("\r\n")
                method, target = lines[0].split(" ")[:2]
            except (UnicodeError, ValueError):
                self._send_and_close(conn, response(400, b"", None))
                return
            headers = {}
            for line in lines[1:]:
                k, sep, v = line.partition(":")
                if sep:
                    headers[k.strip().lower()] = v.strip()
            conn.inbuf = conn.inbuf[end + 4 :]
            try:
                length = int(headers.get("content-length", 0))
            except ValueError:
                length = -1
            conn.head = (method, target, headers, length)
        method, target, headers, length = conn.head
        route = self._match(target.partition("?")[0])
        limit = route.max_body if route is not None else MAX_BODY
        if length < 0 or length > limit:
            self._send_and_close(conn, response(413, b"", None))
            return
        if len(conn.inbuf) < length:
            return
        body = conn.inbuf[:length]
        conn.inbuf = conn.inbuf[length:]
        self._dispatch(conn, route, method, target, headers, body)

    def _dispatch(self, conn, route, method, target, headers, body):
        req = Request(self, conn, method, target, headers, body, conn.peer)
        if route is None:
            handler = self._captive
            if handler is None:
                self._builtin(req)
                return
        else:
            if req.path == route.path:
                # A page's relative links resolve against its folder.
                req.redirect(route.path + "/" + ("?" + req.query if req.query else ""), 301)
                return
            req.subpath = req.path[len(route.path) :]
            handler = route.handler
        try:
            handler(req)
        except Exception as e:  # a service's bug mustn't stop the board's server
            print("webserver: %s on %s: %r" % (route.path if route else "captive", req.path, e))
        if not req.answered:
            req.reply(b"", 500, None)

    def _builtin(self, req):
        if req.path in ("/", "/index.html"):
            titled = [r for r in self.routes if r.title]
            if len(titled) == 1:
                # One service: the board's address opens it.
                req.redirect(titled[0].path + "/", 302)
            else:
                req.reply(self._index())
        elif req.path == "/description.xml" and self._entry is not None:
            req.reply(self._entry.description(req.host), type="text/xml; charset=utf-8")
        else:
            req.reply(b"", 404, None)

    def _index(self):
        name = _esc(_board_name())
        # The browser supplies optional HTML tags. Omit them to save ROMFS space.
        items = "".join('<li><a href="%s/">%s</a>' % (r.path, _esc(r.title)) for r in sorted(self.routes, key=lambda r: r.path) if r.title)
        return (
            "<!DOCTYPE html><meta charset=utf-8>"
            '<meta name=viewport content="width=device-width,initial-scale=1">'
            "<title>%s</title><style>body{font-family:sans-serif;margin:2em}"
            "li{margin:.6em 0;font-size:1.2em}</style><h1>%s</h1><ul>%s</ul>"
            % (name, name, items or "<li>Nothing is served yet.")
        )

    def close(self):
        """Stop serving: every route, every connection the server still holds, and the announcement."""
        global _server
        if self._entry is not None:
            self._entry.withdraw()
            self._entry = None
        if self._timer is not None:
            self._timer.deinit()
            self._timer = None
        for conn in self._pending:
            conn.close()
        self._pending = []
        for r in self.routes:
            r._server = None
        self.routes = []
        self._captive = None
        if self._listener is not None:
            if self._called:
                try:
                    self._listener.setsockopt(netsockets.pool().SOL_SOCKET, 20, None)
                except (OSError, TypeError):
                    pass
            try:
                self._listener.close()
            except OSError:
                pass
            self._listener = None
        if _server is self:
            _server = None


def _esc(text):
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def _board_name():
    try:
        import boarddev

        return boarddev.name()
    except (ImportError, AttributeError, OSError, ValueError):
        return "OmniPython"


_server = None


def start(port=None, bind="0.0.0.0"):
    """Start the board's web server, or return it if it's running.

    The default start, including the first `route`, tries port 80 and then
    8080 if 80 is already in use. Pass a port to listen on that port only.

    Args:
        port (int | None): The port to listen on. Use None to try the default
            ports or keep the port the server runs on already.
        bind (str): The address to listen on. Default all of them.

    Returns:
        Server: The server.

    Raises:
        OSError: The requested listener could not be opened.
        ValueError: The server is running on another port.
    """
    global _server
    if _server is not None:
        if port is not None and port != _server.port:
            raise ValueError("the board's web server runs on port %d already" % _server.port)
        return _server
    try:
        _server = Server(PORT if port is None else port, bind)
    except OSError as e:
        if port is not None or not e.args or e.args[0] not in _ADDR_IN_USE:
            raise
        _server = Server(_FALLBACK_PORT, bind)
    return _server


def server():
    """The board's web server, or None while nothing is served."""
    return _server


def route(path, handler, title=None, *, max_body=MAX_BODY):
    """Answer requests under *path* with *handler*, starting the server if it isn't running.

    Args:
        path (str): Where the service lives, such as ``"/display"``. Its
            page is ``<path>/``; a request for the bare path is sent there.
        handler: Called with each `Request` under *path*, from the server's
            timer. It answers with `Request.reply`, or keeps the connection
            with `Request.take` or `Request.websocket`.
        title (str): What the list at ``/`` calls the service. Default None:
            left out of the list.
        max_body (int): The most bytes of body a request may carry. Default
            `MAX_BODY`; a bigger one gets a 413.

    Returns:
        Route: `Route.remove` stops answering there.

    Raises:
        ValueError: *path* is ``/`` or is served already.
    """
    return start().add(path, handler, title, max_body)


def announce(name=None):
    """Put the board in computers' Network folder, opening the list at ``/``.

    One entry for the board, whatever it serves. Calling it again returns
    the same entry. The board's page and its description answer from here on,
    even before a service has a route: the list at ``/`` says nothing is
    served yet, instead of the connection waiting for a first route.

    Args:
        name (str): The name shown. Default the board's (``boarddev.name()``).

    Returns:
        boardssdp.Entry: The entry, or None where SSDP can't advertise
        (CircuitPython, UDP port 1900 taken); it says why.
    """
    srv = start()
    srv._waiting_for_handler = False
    if srv._entry is not None:
        return srv._entry
    try:
        import boardssdp

        url = ("" if srv.port == 80 else ":%d" % srv.port) + "/"
        srv._entry = boardssdp.advertise(name or _board_name(), url=url, kind="board", port=srv.port, model="OmniPython")
    except (ImportError, OSError) as e:
        print("webserver: not in the Network folder: %s" % e)
    return srv._entry
