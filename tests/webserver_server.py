# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Serve three services on one port for test_webserver.py, on any interpreter.

Usage: micropython webserver_server.py PORT SECONDS

``/echo`` answers with what it was asked (its subpath, query and form), and
``/echo/ws`` echoes WebSocket messages back in upper case. ``/also`` gives
the list a second entry. ``/quiet`` has no title, so the list at ``/`` leaves
it out. Prints ``ready`` once it listens.
"""

import sys
import time

import httpserver
import netsockets

try:
    from time import ticks_diff, ticks_ms
except ImportError:  # CPython
    from multimer import ticks_diff, ticks_ms

sockets = []


def say(text):
    print(text)
    flush = getattr(sys.stdout, "flush", None)
    if flush is not None:
        flush()


def echo(req):
    if req.subpath == "/ws":
        ws = req.websocket()
        if ws is None:
            req.reply(b"", 400, None)
            return
        ws.flush()
        sockets.append(ws)
        return
    if req.subpath == "/boom":
        raise ValueError("a service's bug")
    args = req.args()
    form = req.form() if req.method == "POST" else {}
    req.reply(
        "%s %s %s %s" % (req.method, req.subpath, ",".join("%s=%s" % (k, args[k]) for k in sorted(args)), ",".join("%s=%s" % (k, form[k]) for k in sorted(form))),
        type="text/plain",
    )


def quiet(req):
    req.reply("shh", type="text/plain")


def captive(req):
    req.reply("captive " + req.path, type="text/plain")
    if req.path == "/clear":
        # Reply first, since clearing the last handler can stop the server.
        httpserver.server().captive(None)


def portal_control(req):
    import wifi_manager as wm

    srv = httpserver.server()
    if req.subpath == "/stop":
        portal._close_sockets()
        req.reply(str(portal.pending))
        return
    if req.subpath == "/hotspot-stop":
        from multimer import timers

        wm.stop_hotspot()
        timer_stopped = not any(timer.name == "captive DNS" for timer in timers())
        req.reply(str(not radio.on and _DNS.closed and _DNS.answered and timer_stopped))
        return
    if req.subpath in ("/owned", "/hotspot", "/child"):
        srv.add("/setup/spotify" if req.subpath == "/child" else "/setup", quiet)
    # The real TCP listener is already open. Only captive DNS is faked.
    pool = netsockets.pool
    netsockets.pool = lambda: _DNS
    try:
        wm.networks = lambda: {}
        radio.address = "192.168.4.1" if req.subpath == "/other-network" else "127.0.0.1"
        if req.subpath == "/hotspot":
            wm._radio = lambda: radio
            wm.hotspot = lambda: {"name": "Setup", "password": "letmein123"}
            assert wm.start_hotspot(captive=True) == radio.address
        else:
            assert portal._open_sockets(radio.address) == "http://%s:%d/setup/" % (radio.address, srv.port)
    except ValueError as exc:
        portal._close_sockets()
        req.reply(str(exc), status=500)
        return
    finally:
        netsockets.pool = pool
    req.reply("ok")


class _DNS:
    AF_INET = SOCK_DGRAM = 0
    closed = answered = False

    @staticmethod
    def socket(*args):
        return _DNS()

    @staticmethod
    def getaddrinfo(host, port):
        return [(0, 0, 0, "", (host, port))]

    def bind(self, address):
        assert address == ("0.0.0.0", 53)

    def setblocking(self, on):
        assert not on

    def recvfrom(self, size):
        if _DNS.answered:
            raise OSError
        query = b"\x12\x34\x01\x00\x00\x01" + bytes(6) + b"\x04test\x00\x00\x01\x00\x01"
        return query, ("127.0.0.1", 5000)

    def sendto(self, reply, address):
        _DNS.answered = reply[-4:] == b"\x7f\x00\x00\x01"

    def close(self):
        _DNS.closed = True


class _Radio:
    on = False

    def ap_on(self):
        return self.on

    def start_ap(self, name, password):
        self.on = True
        return self.address

    def stop_ap(self):
        self.on = False


radio = _Radio()


def captive_control(req):
    srv = httpserver.server()
    if req.subpath == "/announce":
        import boardssdp

        # Keep the real HTTP description without opening a multicast socket.
        advertise = boardssdp.advertise
        boardssdp.advertise = lambda name, url, kind, port, model: boardssdp.Entry(
            None, name, url, kind, port, "/description.xml", model, None,
        )
        try:
            assert httpserver.announce("Announced board") is not None
        finally:
            boardssdp.advertise = advertise
        req.reply("ok")
        return
    if req.subpath == "/remove":
        req.reply("ok")
        temporary = srv.add("/temporary", quiet)
        for route in list(srv.routes):
            if route is not temporary:
                route.remove()
        temporary.remove()
        return
    srv.captive(None if req.subpath == "/off" else captive)
    if req.subpath == "/alone":
        for route in list(srv.routes):
            route.remove()
    req.reply("ok")


_authorized = None


def guarded(req):
    global _authorized
    if req.subpath == "/result":
        req.reply(str(_authorized))
        return
    if req.subpath == "/password":
        # An open window still requires credentials when a password is set.
        _authorized = req.authorize("board:pass", allow_open=True)
    else:
        # The test sets the elapsed boot time in seconds.
        now = int(req.args()["elapsed"])
        _authorized = req.authorize(None, allow_open=now < 15 * 60)
    if _authorized is True:
        req.reply("authorized")


def check_fallback(port):
    import errno
    import socket

    class Ports:
        def __getattr__(self, name):
            return getattr(socket, name)

        def getaddrinfo(self, host, requested):
            tried.append(requested)
            return socket.getaddrinfo(host, {80: port, 8080: 0}[requested])

    tried = []
    pool = netsockets.pool
    netsockets.pool = Ports
    try:
        try:
            httpserver.start(80, bind="127.0.0.1")
        except OSError as e:
            assert e.args[0] == errno.EADDRINUSE, e
        else:
            raise AssertionError("an explicit port must fail if busy")
        assert tried == [80], tried
        assert httpserver.server() is None

        srv = httpserver.start(bind="127.0.0.1")
        assert tried == [80, 80, 8080], tried
        assert srv.port == 8080 and srv.url().endswith(":8080/")
        assert httpserver.start() is srv
    finally:
        if httpserver.server() is not None:
            httpserver.server().close()
        netsockets.pool = pool
    say("port fallback checks passed")


def check_default_port_permission_error():
    import errno
    import socket

    class Ports:
        def __getattr__(self, name):
            return getattr(socket, name)

        def getaddrinfo(self, host, requested):
            tried.append(requested)
            if requested == 80:
                raise OSError(errno.EACCES)
            return socket.getaddrinfo(host, 0)

    tried = []
    pool = netsockets.pool
    netsockets.pool = Ports
    try:
        try:
            httpserver.start(bind="127.0.0.1")
        except OSError as e:
            assert e.args[0] == errno.EACCES, e
        else:
            raise AssertionError("a permission error must propagate")
        assert tried == [80], tried
        assert httpserver.server() is None
    finally:
        if httpserver.server() is not None:
            httpserver.server().close()
        netsockets.pool = pool


class _AbortedAccept:
    def __init__(self, code):
        self.code = code

    def accept(self):
        raise OSError(self.code)


def check_accept(port):
    import errno
    import socket

    # Drive the same poll callback in both interpreters without a timer.
    on_connect = httpserver._on_connect
    httpserver._on_connect = lambda *args: True
    try:
        srv = httpserver.Server(port, "127.0.0.1")
    finally:
        httpserver._on_connect = on_connect
    listener = srv._listener
    client = socket.socket()
    try:
        srv.add("/quiet", quiet)
        for code in (128, 113, errno.ENOTCONN, errno.ECONNABORTED, errno.ECONNRESET, getattr(errno, "EPROTO", 71)):
            srv._listener = _AbortedAccept(code)
            srv.poll()
            assert not srv._pending
        srv._listener = listener
        client.settimeout(2)
        client.connect(socket.getaddrinfo("127.0.0.1", port)[0][-1])
        client.sendall(b"GET /quiet/ HTTP/1.1\r\nHost: x\r\n\r\n")
        client.setblocking(False)
        body = b""
        started = ticks_ms()
        while ticks_diff(ticks_ms(), started) < 2000:
            srv.poll()
            try:
                chunk = client.recv(1024)
            except OSError as e:
                if not httpserver.again(e):
                    raise
                time.sleep(0.005)
                continue
            if not chunk:
                break
            body += chunk
        assert body.endswith(b"\r\n\r\nshh"), body
        listener.close()
        try:
            srv.poll()
        except OSError as e:
            assert e.args[0] in (errno.EBADF, getattr(errno, "WSAENOTSOCK", 10038)), e
        else:
            raise AssertionError("poll accepted a closed listener")
    finally:
        client.close()
        srv._listener = listener
        srv.close()
    say("accept checks passed")


def main():
    port = int(sys.argv[1])
    if sys.argv[2] == "--check-accept":
        check_accept(port)
        return
    if sys.argv[2] == "--check-fallback":
        check_default_port_permission_error()
        check_fallback(port)
        return
    secs = int(sys.argv[2])
    httpserver.start(port)
    httpserver.route("/echo", echo, title="Echo <one>")
    httpserver.route("/also", quiet, title="Also")
    httpserver.route("/quiet", quiet)
    httpserver.route("/captive", captive_control)
    httpserver.route("/guard", guarded)
    from wifi_manager import _Setup

    global portal
    portal = _Setup(None, None, 5, False)
    httpserver.route("/portal", portal_control)
    say("ready")
    t0 = ticks_ms()
    while ticks_diff(ticks_ms(), t0) < secs * 1000:
        for ws in list(sockets):
            msg = ws.recv()
            if msg is not None:
                ws.send(msg[1].decode().upper())
            ws.flush()
            if ws.closed:
                sockets.remove(ws)
                say("ws closed")
        time.sleep(0.005)
    httpserver.server().close()


main()
