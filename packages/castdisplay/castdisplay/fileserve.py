# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Serve this device's own files over HTTP, for a DLNA renderer to play.

A renderer plays what it fetches by URL (`castdisplay.dlna`), so a video on
a board's flash or card needs a URL first. `FileServer` gives each file you
`share` one, and serves it a piece at a time from `poll`, which you call
from a timer. Nothing blocks, so the app and the screen keep their turns
while a TV reads a film::

    from castdisplay import dlna, fileserve

    files = fileserve.FileServer()
    url = files.url(files.share("/videos/clip.mp4"), fileserve.own_address())
    tv = dlna.find()[0]
    tv.play(url)
    ...                                   # files.poll() from a timer
    tv.stop()
    files.close()

Only shared files are served: a request for anything else gets 404. It
answers ``GET`` and ``HEAD``, with ``Range`` for a renderer that seeks, and
the DLNA headers a TV asks for. It runs on MicroPython on a board with
Wi-Fi, on MicroPython on a computer, and on CPython.
"""

import os
import socket

from . import dlna

#: The port it listens on, unless you give one.
PORT = 8091
#: Bytes read from the file at a time.
CHUNK = 4096
#: Bytes it sends to each renderer in one `poll`, at most, so one call
#: never holds the interpreter for long.
BUDGET = 16384
#: Renderers served at once; a newer one closes the oldest. A board has
#: about ten sockets in all.
CLIENTS = 3
#: Polls a renderer may take to send its request before it's dropped.
REQUEST_POLLS = 500
_MAX_HEADER = 4096

# What a non-blocking socket raises when nothing is waiting: EAGAIN,
# EINPROGRESS, BSD's EWOULDBLOCK, Windows' WSAEWOULDBLOCK and WSAEINPROGRESS.
_AGAIN = (11, 115, 35, 10035, 10036)
_SAFE = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_.~"
_FEATURES = "DLNA.ORG_OP=01;DLNA.ORG_CI=0;DLNA.ORG_FLAGS=01700000000000000000000000000000"


def _again(e):
    return bool(e.args) and e.args[0] in _AGAIN


def quote(name):
    """*name* as it goes in a URL: anything but letters, digits and ``-_.~`` as ``%XX``."""
    out = ""
    for b in name.encode():
        out += chr(b) if chr(b) in _SAFE else "%%%02X" % b
    return out


def unquote(text):
    """Undo `quote`: each ``%XX`` back to its byte."""
    raw = text.encode()
    out = bytearray()
    i = 0
    while i < len(raw):
        if raw[i] == 37 and i + 2 < len(raw):  # "%"
            try:
                out.append(int(raw[i + 1 : i + 3], 16))
                i += 3
                continue
            except ValueError:
                pass
        out.append(raw[i])
        i += 1
    return out.decode()


def own_address(toward="192.0.2.1"):
    """This device's address on the network, as a renderer reaches it.

    On a board it's the Wi-Fi station's address, or the Ethernet port's. On
    a computer it's the address it would send to *toward* from.

    Raises:
        OSError: There's no network to be reached on.
    """
    try:
        import network
    except ImportError:
        network = None
    if network is not None:
        for name in ("WLAN", "LAN"):
            make = getattr(network, name, None)
            if make is None:
                continue
            try:
                nic = make(network.STA_IF) if name == "WLAN" else make()
                if nic.isconnected():
                    return nic.ifconfig()[0]
            except (OSError, ValueError, TypeError, AttributeError):
                continue
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(socket.getaddrinfo(toward, 9)[0][-1])
        address = s.getsockname()[0]
    except (OSError, AttributeError) as exc:
        raise OSError("no network address here: %s" % exc)
    finally:
        s.close()
    if address.startswith("0."):
        raise OSError("no network address here")
    return address


def _size(path):
    return os.stat(path)[6]


def byte_range(value, size):
    """``(first, last)`` of a ``Range: bytes=`` header for a file of *size*
    bytes, or None when it isn't one range inside the file."""
    if not value.startswith("bytes=") or "," in value:
        return None
    a, _, b = value[6:].strip().partition("-")
    try:
        if a:
            first = int(a)
            last = int(b) if b else size - 1
        else:
            first = max(0, size - int(b))  # the last n bytes
            last = size - 1
    except ValueError:
        return None
    if first >= size or last < first:
        return None
    return first, min(last, size - 1)


class _Client:
    def __init__(self, sock, addr):
        sock.setblocking(False)
        self.sock = sock
        self.addr = addr
        self.inbuf = b""
        self.out = b""
        self.file = None
        self.left = 0  # file bytes still to send
        self.polls = 0
        self.key = None  # the URL path it asked for, once it has

    def close(self):
        if self.file is not None:
            try:
                self.file.close()
            except OSError:
                pass
            self.file = None
        try:
            self.sock.close()
        except OSError:
            pass


class FileServer:
    """Serves the files you share, to any renderer that asks, from `poll`.

    Args:
        port (int): The port to listen on; 0 lets the system choose one
            (on CPython).
        budget (int): Bytes sent to each renderer in one `poll`, at most.
        log (callable): Where to say who asked for what; nowhere by default.

    Attributes:
        port (int): The port it listens on.
        requests (int): Requests answered.
        sent (int): Bytes sent, in all.

    Raises:
        OSError: The port is taken.
    """

    def __init__(self, port=PORT, budget=BUDGET, log=None):
        self.port = port
        self.budget = budget
        self._log = log
        self._shared = {}  # URL path ("/1/clip.mp4") -> file path
        self._next = 1
        self._clients = []
        self.requests = 0
        self.sent = 0
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        except (OSError, AttributeError):
            pass
        try:
            s.bind(socket.getaddrinfo("0.0.0.0", port)[0][-1])
            s.listen(CLIENTS)
        except OSError:
            s.close()
            raise
        s.setblocking(False)
        self._listener = s
        if not port:
            self.port = s.getsockname()[1]  # one the system chose

    def share(self, path):
        """Serve the file at *path*, and return the URL path it's served at,
        such as ``/1/clip.mp4``. Sharing it again gives the same one.

        Raises:
            OSError: There's no such file.
        """
        _size(path)
        for key, kept in self._shared.items():
            if kept == path:
                return key
        name = path.replace("\\", "/").rsplit("/", 1)[-1]
        key = "/%d/%s" % (self._next, quote(name))
        self._next += 1
        self._shared[key] = path
        return key

    def unshare(self, key=None):
        """Stop serving the file at the URL path *key*, or every file with
        no *key*. A renderer still reading it is cut off."""
        if key is None:
            self._shared = {}
        else:
            self._shared.pop(key, None)
        keep = []
        for c in self._clients:
            if c.key and c.key not in self._shared:
                c.close()
            else:
                keep.append(c)
        self._clients = keep

    def url(self, key, host):
        """The whole URL of the URL path *key*, at the address *host*."""
        return "http://%s:%d%s" % (host, self.port, key)

    def stats(self):
        """``{"requests", "sent", "clients"}``: what it has served, and how
        many renderers are connected now."""
        return {"requests": self.requests, "sent": self.sent, "clients": len(self._clients)}

    def poll(self, _timer=None):
        """Take new renderers, read their requests and send what's due.
        Call it often, from a timer: every 20 ms keeps a video fed."""
        self._accept()
        keep = []
        for c in self._clients:
            try:
                alive = self._step(c)
            except OSError as exc:
                if self._log:
                    self._log("castdisplay.fileserve: %s dropped: %s" % (c.addr[0], exc))
                alive = False
            if alive:
                keep.append(c)
            else:
                c.close()
        self._clients = keep

    def close(self):
        """Stop serving, and close every connection."""
        for c in self._clients:
            c.close()
        self._clients = []
        if self._listener is not None:
            self._listener.close()
            self._listener = None

    def _accept(self):
        while self._listener is not None:
            try:
                sock, addr = self._listener.accept()
            except OSError as e:
                if _again(e):
                    return
                raise
            if len(self._clients) >= CLIENTS:
                self._clients.pop(0).close()
            self._clients.append(_Client(sock, addr))

    def _step(self, c):
        # False once the connection is done with.
        if c.key is None:
            return self._read_request(c)
        budget = self.budget
        while budget > 0:
            if not c.out:
                if c.left <= 0 or c.file is None:
                    return False  # all sent, and the answer said Connection: close
                c.out = c.file.read(min(CHUNK, c.left))
                if not c.out:
                    return False
                c.left -= len(c.out)
            try:
                n = c.sock.send(c.out)
            except OSError as e:
                if _again(e):
                    return True
                raise
            if not n:
                return True
            c.out = c.out[n:]
            self.sent += n
            budget -= n
        return True

    def _read_request(self, c):
        c.polls += 1
        try:
            got = c.sock.recv(1024)
        except OSError as e:
            if not _again(e):
                raise
            got = None
        if got == b"":
            return False
        if got:
            c.inbuf += got
        end = c.inbuf.find(b"\r\n\r\n")
        if end < 0:
            return c.polls < REQUEST_POLLS and len(c.inbuf) < _MAX_HEADER
        self.requests += 1
        c.key = ""
        c.out = self._answer(c, c.inbuf[:end].decode())
        return self._step(c)

    def _answer(self, c, request):
        # The answer's head; a file to send is left open in c.file.
        lines = request.split("\r\n")
        parts = lines[0].split()
        headers = {}
        for line in lines[1:]:
            k, _, v = line.partition(":")
            headers[k.strip().lower()] = v.strip()
        method = parts[0] if parts else ""
        asked = unquote(parts[1].split("?", 1)[0]) if len(parts) > 1 else ""
        if method not in ("GET", "HEAD"):
            return b"HTTP/1.1 405 Method Not Allowed\r\nAllow: GET, HEAD\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
        key = None
        for k in self._shared:
            if unquote(k) == asked:
                key = k
        try:
            path = self._shared[key]
            size = _size(path)
        except (KeyError, OSError):
            return b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
        c.key = key
        first, last = 0, size - 1
        status = "200 OK"
        extra = ""
        if "range" in headers:
            span = byte_range(headers["range"], size)
            if span is None:
                return ("HTTP/1.1 416 Range Not Satisfiable\r\nContent-Range: bytes */%d\r\nContent-Length: 0\r\nConnection: close\r\n\r\n" % size).encode()
            first, last = span
            status = "206 Partial Content"
            extra = "Content-Range: bytes %d-%d/%d\r\n" % (first, last, size)
        if "getcontentfeatures.dlna.org" in headers:
            extra += "contentFeatures.dlna.org: %s\r\n" % _FEATURES
        if "transfermode.dlna.org" in headers:
            extra += "transferMode.dlna.org: %s\r\n" % headers["transfermode.dlna.org"]
        length = last - first + 1 if size else 0
        if self._log:
            self._log("castdisplay.fileserve: %s %s %s bytes %d-%d" % (c.addr[0], method, asked, first, last))
        if method == "GET" and length:
            c.file = open(path, "rb")
            c.file.seek(first)
            c.left = length
        mime = dlna.mime_for("http://h" + asked)
        return (
            "HTTP/1.1 %s\r\nContent-Type: %s\r\nContent-Length: %d\r\nAccept-Ranges: bytes\r\n%sConnection: close\r\n\r\n"
            % (status, mime, length, extra)
        ).encode()
