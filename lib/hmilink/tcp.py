# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""TCP transport: one frame per line, and a browser beside it.

A device::

    from hmilink import tcp
    device.add(tcp.serve(page="index.html"))

A panel in Python::

    panel = hmilink.Panel(tcp.connect("192.168.1.42"))

The device answers at ``/hmi`` on the board's web server
(`omnipython.webserver`, port 80), beside the board's other services. A
panel in a browser opens ``http://192.168.1.42/hmi/`` and gets the page,
and the page opens the WebSocket ``ws`` next to it, one text frame per
message::

    new WebSocket(new URL("ws", location.href).href.replace(/^http/, "ws"))

A panel in Python asks the same path to switch to hmilink's own framing,
newline-delimited frames, with an HTTP ``Upgrade: hmilink``. Neither the
device nor the panel knows which framing it got.

A device that announces itself over mDNS and SSDP needs no address typed
in. It answers under the board's name (``boarddev.name()``, or the name
given)::

    device.add(tcp.serve(page="index.html", announce=True))

A panel in Python finds it by that name::

    name, (host, port) = tcp.find("kitchen")[0]
    panel = hmilink.Panel(tcp.connect(host, port))

A phone opens ``http://kitchen.local/hmi/`` when the board's hostname is
its name, as ``wifi_manager`` makes it, and an mDNS browser app lists it as a
web page. A device with a page also puts the board in the Network folder of
Windows' File Explorer, where a double click opens the board's page.

``serve(9000)`` gives the device a port of its own instead, for a program
that runs no web server: the port decides per connection from its first
bytes, a line that starts with ``GET`` is HTTP (the page, or an upgrade to
either framing) and anything else is newline-delimited frames.

Frames are bytes with no newline in them, which JSON never has.

Nothing blocks: a listener's ``accept()`` and a link's ``recv()`` return
``None`` when nothing is waiting, and ``send()`` queues what the socket
won't take yet, to go out on the next ``flush()`` or ``poll()``.

Runs on MicroPython and CPython with ``socket``. On CircuitPython pass
``pool=socketpool.SocketPool(wifi.radio)``. Announcing and finding use each
of two modules the device has: ``mdns`` (CircuitPython's, the one in
OmniPython firmware, or on a computer omnipython-desktop's) and OmniPython's
``omnipython.ssdp``. A device with only one still finds a device with only the other,
as long as one side announces the way the other finds. CircuitPython can
find over SSDP but not announce over it.
"""

import sys

from omnipython import webserver

try:
    import socket as _socket
except ImportError:
    _socket = None

_again = webserver.again

#: The DNS-SD service a device announces, over ``_tcp``.
SERVICE_TYPE = "_hmilink"

#: The SSDP device kind a device announces (``omnipython.ssdp.device_type``), and the
#: header its answers carry the port in.
SSDP_KIND = "hmilink"
PORT_HEADER = "PORT.HMILINK.OMNIPYTHON.ORG"
#: The header its answers carry the path in, when it answers on the board's web server.
PATH_HEADER = "PATH.HMILINK.OMNIPYTHON.ORG"

#: The path a device answers at on the board's web server.
PATH = "/hmi"

_RECV = 1024
_MAX_HEADER = 4096
# Asking an HTTP server to switch to hmilink's lines, and its yes.
_UPGRADE = b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: hmilink\r\nConnection: Upgrade\r\n\r\n"


def ws_frame(payload, opcode=1):
    """A server-to-client WebSocket frame (unmasked) around ``payload``."""
    return webserver.ws_header(len(payload), opcode) + payload


def _ws_accepted(key):
    return (
        b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
        b"Connection: Upgrade\r\nSec-WebSocket-Accept: " + webserver.ws_accept(key) + b"\r\n\r\n"
    )


class Link:
    """One connection. Made by a listener's ``accept()`` or by ``connect()``."""

    def __init__(self, sock, page=None, inbuf=b""):
        sock.setblocking(False)
        try:
            # Every frame is small and wanted now: no Nagle. IPPROTO_TCP is 6
            # and TCP_NODELAY is 1 on Linux, Windows, lwIP and macOS.
            sock.setsockopt(6, 1, 1)
        except (OSError, AttributeError):
            pass
        self.sock = sock
        # CircuitPython's sockets read only into a buffer: recv_into, no recv.
        self._buf = None if hasattr(sock, "recv") else bytearray(_RECV)
        self.page = page
        self.closed = False
        self.hmi_id = 0
        self._in = inbuf
        self._out = b""
        self.ws = None  # None until the first line says; then False (lines) or True
        self._held = []  # frames to send once the first line has said which framing
        self._close_after_flush = False
        self._answer = False  # a panel's: the device's yes to its asking is still to come

    # -- out --

    def busy(self):
        """True while something is still queued to send."""
        return len(self._out) > 0 or len(self._held) > 0

    def send(self, frame):
        """Queue one frame and try to send it now."""
        if self.closed:
            return
        if self.ws is None:
            self._held.append(frame)
            return
        if self.ws:
            self._out += ws_frame(frame)
        else:
            self._out += frame + b"\n"
        self.flush()

    def _decided(self, ws):
        self.ws = ws
        held, self._held = self._held, []
        for frame in held:
            self.send(frame)

    def flush(self):
        """Send what the socket will take. Call it from the poll loop."""
        while self._out and not self.closed:
            try:
                n = self.sock.send(self._out)
            except OSError as e:
                if _again(e):
                    return
                self.close()
                return
            if not n:
                return
            self._out = self._out[n:]
        if self._close_after_flush and not self._out:
            self.close()

    # -- in --

    def _fill(self):
        try:
            if self._buf is None:
                data = self.sock.recv(_RECV)
            else:
                data = bytes(memoryview(self._buf)[: self.sock.recv_into(self._buf)])
        except OSError as e:
            if _again(e):
                return False
            self.close()
            return False
        if not data:
            self.close()
            return False
        self._in += data
        return True

    def recv(self):
        """One frame, or None when none is complete yet."""
        while not self.closed:
            frame = self._parse()
            if frame is not None:
                if frame == b"":
                    continue
                return frame
            if not self._fill():
                return None
        return None

    def _parse(self):
        if self._answer:
            end = self._in.find(b"\r\n\r\n")
            if end < 0:
                if len(self._in) > _MAX_HEADER:
                    self.close()
                return None
            if not self._in.startswith(b"HTTP/1.1 101"):
                print("hmilink: no device here: %s" % self._in.split(b"\r\n", 1)[0].decode())
                self.close()
                return None
            self._in = self._in[end + 4 :]
            self._answer = False
        buf = self._in
        if self.ws is None:
            i = buf.find(b"\n")
            if i < 0:
                if len(buf) > _MAX_HEADER:
                    self.close()
                return None
            if buf[:4] == b"GET ":
                return self._http()
            self._decided(False)
        if self.ws is False:
            i = buf.find(b"\n")
            if i < 0:
                return None
            frame = buf[:i]
            self._in = buf[i + 1 :]
            if frame.endswith(b"\r"):
                frame = frame[:-1]
            return frame
        return self._ws_parse()

    # -- HTTP and WebSocket --

    def _http(self):
        buf = self._in
        end = buf.find(b"\r\n\r\n")
        if end < 0:
            if len(buf) > _MAX_HEADER:
                self.close()
            return None
        head = buf[:end].decode()
        self._in = buf[end + 4 :]
        lines = head.split("\r\n")
        target = lines[0].split(" ")[1] if " " in lines[0] else "/"
        headers = {}
        for line in lines[1:]:
            if ":" in line:
                k, v = line.split(":", 1)
                headers[k.strip().lower()] = v.strip()
        upgrade = headers.get("upgrade", "").lower()
        key = headers.get("sec-websocket-key")
        if key and "websocket" in upgrade:
            self._out += _ws_accepted(key)
            self._decided(True)
            self.flush()
            return b""
        if upgrade == "hmilink":
            self._out += _UPGRADE
            self._decided(False)
            self.flush()
            return b""
        body = _page_bytes(self.page) if self.page is not None and target.split("?")[0] in ("/", "/index.html") else None
        if body is None:
            self._out += b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
        else:
            self._out += (
                b"HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\n"
                b"Cache-Control: no-cache\r\nConnection: close\r\nContent-Length: "
                + str(len(body)).encode()
                + b"\r\n\r\n"
                + body
            )
        self._close_after_flush = True
        self.flush()
        return None

    def _ws_parse(self):
        got = webserver.ws_parse(self._in, 1 << 20)
        if got is None:
            return None
        if got is False:
            self.close()
            return None
        opcode, payload, used = got
        self._in = self._in[used:]
        if opcode in (webserver.TEXT, webserver.BINARY):
            return payload
        if opcode == webserver.CLOSE:
            self._out += ws_frame(b"", webserver.CLOSE)
            self._close_after_flush = True
            self.flush()
            return None
        if opcode == webserver.PING:
            self._out += ws_frame(payload, webserver.PONG)
            self.flush()
        return b""

    def close(self):
        if not self.closed:
            self.closed = True
            try:
                self.sock.close()
            except OSError:
                pass


class _Announced:
    # What a device on its own port and one on the web server share: being
    # announced, and handing out the links that came.

    path = None
    page = None

    def _start_announcing(self, announce):
        self.name = None
        self._mdns = None
        self._ssdp = None
        self._board = None
        if announce:
            self._announce(None if announce is True else announce)

    def _announce(self, name):
        if name is None:
            try:
                import boarddev
            except ImportError:
                raise ImportError("announce=True needs OmniPython's boarddev for the board's name; or pass announce=\"a-name\"")
            name = boarddev.name()
        missing = []
        try:
            self._mdns = self._announce_mdns(name)
        except (ImportError, OSError, RuntimeError) as e:  # RuntimeError: another mdns.Server runs
            missing.append(("mDNS", e))
        try:
            self._ssdp = self._announce_ssdp(name)
        except (ImportError, OSError) as e:
            missing.append(("SSDP", e))
        if self._mdns is None and self._ssdp is None:
            _neither(missing, "announce")
        for way, e in missing:
            print("hmilink: %r not announced over %s: %s" % (name, way, e))
        self.name = name

    def _announce_mdns(self, name):
        server = _mdns_server()
        txt = ["path=%s" % self.path] if self.path else None
        try:
            server.instance_name = name
            server.advertise_service(service_type=SERVICE_TYPE, protocol="_tcp", port=self.port, txt_records=txt)
            if self.page is not None:
                server.advertise_service(service_type="_http", protocol="_tcp", port=self.port, txt_records=["path=%s/" % (self.path or "")])
        except BaseException:
            server.deinit()
            raise
        return server

    def _announce_ssdp(self, name):
        ssdp = _ssdp()
        headers = {PORT_HEADER: str(self.port)}
        if self.path:
            # The board itself is in the Network folder once, pointing at
            # its page, which lists this one. This entry is for `find`.
            headers[PATH_HEADER] = self.path
            if self.page is not None:
                self._board = webserver.announce()
            return ssdp.advertise(name, kind=SSDP_KIND, listed=False, headers=headers)
        page = self.page is not None
        # With a page it shows in the Network folder, and opens the page.
        return ssdp.advertise(name, url=":%d/" % self.port if page else None, kind=SSDP_KIND, listed=page, headers=headers)

    def _stop_announcing(self):
        if self._mdns is not None:
            self._mdns.deinit()
            self._mdns = None
        if self._ssdp is not None:
            self._ssdp.withdraw()
            self._ssdp = None
        self._board = None  # the web server's, withdrawn with its last service


class Service(_Announced):
    """A device on the board's web server, at ``/hmi``. ``accept()`` returns a Link or None, never blocks.

    Made by `serve` with no port. It answers ``GET /hmi/`` with the page,
    ``/hmi/ws`` with a WebSocket, and a request with ``Upgrade: hmilink``
    by switching to newline-delimited frames.

    Attributes:
        port (int): The web server's port.
        path (str): Where it answers.
        url (str or None): The page's address, when the board has one.
    """

    def __init__(self, page=None, path=PATH, announce=False, title="Panel"):
        self.page = page
        self.path = path
        self._links = []
        srv = webserver.start()
        self._route = srv.add(path, self._request, title if page is not None else None)
        self.port = srv.port
        self.url = self._route.url
        try:
            self._start_announcing(announce)
        except BaseException:
            self._route.remove()
            raise

    def _request(self, req):
        upgrade = req.headers.get("upgrade", "").lower()
        if upgrade == "hmilink":
            conn = req.take()
            link = Link(conn.sock, inbuf=conn.inbuf)
            link._out = _UPGRADE
            link._decided(False)
            link.flush()
            self._links.append(link)
        elif req.subpath == "/ws" and "websocket" in upgrade and req.headers.get("sec-websocket-key"):
            key = req.headers["sec-websocket-key"]
            conn = req.take()
            link = Link(conn.sock, inbuf=conn.inbuf)
            link._out = _ws_accepted(key)
            link._decided(True)
            link.flush()
            self._links.append(link)
        elif req.subpath in ("/", "/index.html") and self.page is not None:
            req.reply(_page_bytes(self.page), headers={"Cache-Control": "no-cache"})
        else:
            req.reply(b"", 404, None)

    def accept(self):
        return self._links.pop(0) if self._links else None

    def close(self):
        self._stop_announcing()
        for link in self._links:
            link.close()
        self._links = []
        self._route.remove()


class Listener(_Announced):
    """A listening port of its own. ``accept()`` returns a Link or None, never blocks."""

    def __init__(self, port, bind="0.0.0.0", page=None, backlog=4, pool=None, announce=False):
        self.page = page
        mod = pool or _socket
        if mod is None:
            raise ImportError("no socket module; pass pool=socketpool.SocketPool(wifi.radio)")
        s = mod.socket()
        try:
            s.setsockopt(mod.SOL_SOCKET, mod.SO_REUSEADDR, 1)
        except (OSError, AttributeError):
            pass
        s.bind(mod.getaddrinfo(bind, port)[0][-1])
        s.listen(backlog)
        s.setblocking(False)
        self.sock = s
        self.port = port
        try:
            self._start_announcing(announce)
        except BaseException:
            s.close()
            raise

    def accept(self):
        try:
            client, _addr = self.sock.accept()
        except OSError as e:
            if _again(e):
                return None
            raise
        return Link(client, page=self.page)

    def close(self):
        self._stop_announcing()
        try:
            self.sock.close()
        except OSError:
            pass


def serve(port=None, bind="0.0.0.0", page=None, pool=None, announce=False, path=PATH):
    """Answer panels. ``page`` (bytes, a path or a callable) is what a browser gets.

    With no ``port``, the device answers at ``path`` (``/hmi``) on the
    board's web server, `omnipython.webserver`, on port 80 beside the
    board's other services: the page at ``/hmi/``. With a ``port``, it
    listens on that port of its own (``bind`` and ``pool`` are for that),
    the page at ``/``.

    ``announce=True`` answers under the board's name, ``boarddev.name()``;
    ``announce="kitchen"`` picks the name. Over mDNS it is an
    ``_hmilink._tcp`` service, and with a ``page`` an ``_http._tcp`` one too.
    Over SSDP it is an ``hmilink`` device, and with a ``page`` the board
    shows in the Network folder. `find` finds it either way. It announces
    over each of the two the device has, says which it can't, and raises
    only when it has neither. The announcement ends at ``close()``. Only one
    ``mdns.Server`` can run at a time, so while a program announces
    something else over mDNS, this announces over SSDP alone.
    """
    if port is None:
        return Service(page=page, path=path, announce=announce)
    return Listener(port, bind=bind, page=page, pool=pool, announce=announce)


def _page_bytes(page):
    if callable(page):
        page = page()
    if isinstance(page, str):
        with open(page, "rb") as f:
            return f.read()
    return page


def _mdns_server():
    try:
        import mdns
    except ImportError:
        raise ImportError(
            "no mdns module (CircuitPython's, OmniPython firmware's, "
            "or on a computer pip install omnipython-desktop)"
        ) from None
    if sys.implementation.name == "circuitpython":
        import wifi

        return mdns.Server(wifi.radio)
    return mdns.Server(None)


def _ssdp():
    try:
        from omnipython import ssdp
    except ImportError:
        raise ImportError("no ssdp module (OmniPython's)") from None
    return ssdp


def _neither(errors, what):
    """Raise for a device that can neither *what* over mDNS nor over SSDP."""
    text = "can't %s here: %s" % (what, "; ".join("%s: %s" % (way, e) for way, e in errors))
    if all(isinstance(e, ImportError) for _, e in errors):
        raise ImportError(text)
    raise OSError(text)


def _find_mdns(name, timeout):
    server = _mdns_server()
    try:
        found = []
        for service in server.find(service_type=SERVICE_TYPE, protocol="_tcp", timeout=timeout):
            if service.ipv4_address is None:
                continue
            if name is not None and service.instance_name != name:
                continue
            found.append((service.instance_name, (str(service.ipv4_address), service.port)))
        return found
    finally:
        server.deinit()


def _find_ssdp(name, timeout):
    ssdp = _ssdp()
    found = []
    for answer in ssdp.search(kind=SSDP_KIND, seconds=timeout):
        who = answer.get(ssdp.NAME_HEADER.lower())
        port = answer.get(PORT_HEADER.lower())
        if who is None or port is None or (name is not None and who != name):
            continue
        found.append((who, (answer["host"], int(port))))
    return found


def find(name=None, timeout=2):
    """``[(name, (host, port)), ...]`` of the devices announcing themselves
    with ``serve(..., announce=...)``, over mDNS and SSDP, each device once.
    With ``name``, only that device: a list of one, or empty. Blocks for up
    to ``timeout`` seconds for each of the two; once mDNS has found the one
    named, it doesn't wait on SSDP.
    """
    found = []
    errors = []
    for way, ask in (("mDNS", _find_mdns), ("SSDP", _find_ssdp)):
        try:
            items = ask(name, timeout)
        except (ImportError, OSError, RuntimeError) as e:
            errors.append((way, e))
            continue
        for item in items:
            if item not in found:
                found.append(item)
        if name is not None and found:
            break
    if len(errors) == 2:
        _neither(errors, "find")
    return found


def connect(host, port=webserver.PORT, pool=None, path=PATH):
    """A link to a device, as a panel. Blocks while connecting.

    It asks *path* on *port* to switch to hmilink's frames (an HTTP
    ``Upgrade: hmilink``), which a device answers on the board's web server
    and on a port of its own alike. ``path=None`` skips the asking, for a
    device on a port of its own from before there was any.
    """
    mod = pool or _socket
    if mod is None:
        raise ImportError("no socket module; pass pool=socketpool.SocketPool(wifi.radio)")
    s = mod.socket()
    s.connect(mod.getaddrinfo(host, port)[0][-1])
    link = Link(s)
    if path is not None:
        # Frames may follow the asking at once: the device reads them after it.
        link._out = ("GET %s HTTP/1.1\r\nHost: %s\r\nUpgrade: hmilink\r\nConnection: Upgrade\r\n\r\n" % (path.rstrip("/") + "/", host)).encode()
        link._answer = True
    link._decided(False)  # a panel's own link speaks lines from the start
    link.flush()
    return link
