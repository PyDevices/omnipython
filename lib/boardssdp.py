# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Show a board in a computer's Network folder, and find what's on the network, with SSDP.

SSDP is how routers, TVs and printers show up in the Network folder of
Windows' File Explorer: a double click there opens the page the device
names. `advertise` puts an entry of yours in that list, and `search` asks
the network what's on it::

    import boardssdp

    h = boardssdp.advertise("Kitchen display", url="http://192.168.1.50/")
    ...
    h.withdraw()  # gone from the folder at once

    for found in boardssdp.search(kind="board"):
        print(found["host"], found["location"])

One service per board answers for every entry. The first `advertise`
starts it on UDP port 1900, where only one socket can listen, so two apps
that advertise share it; it closes when the last entry is withdrawn. It
runs on a ``multimer.every`` timer, so the app keeps running while it
answers.

Each entry needs a description, a short XML file the computer fetches to
learn its name and page. The board's web server (`httpserver`,
on port 80) serves it for every entry, under ``/ssdp/``. A server of your
own passes ``port`` and answers ``GET /description.xml`` with
`Entry.description` instead.

`search` needs no service: it asks from a short-lived socket of its own,
on any port. On a computer it sends from the address the computer routes
through, so the question doesn't leave by a virtual adapter (WSL's, a
VPN's) that nothing answers on.

Where it works:

- MicroPython on ESP32 and on the Pico W boards (rp2): both.
- CPython on a computer: both. On Windows, Windows' own SSDP service
  shares port 1900. Inside WSL, Windows' firewall for WSL turns away the
  answers and the questions by default, so run it from Windows' Python.
- CircuitPython: `search` only. Its ``socketpool`` can't join a multicast
  group, so `advertise` raises ``OSError``.
- MicroPython's unix and Windows ports: both. With no ``machine.unique_id``
  there, an entry's UUID comes from the computer: its machine id
  (``/etc/machine-id``) where it keeps one, or else its name.
"""

import sys
import time

from multimer import every
from netsockets import pool as _pool

# MicroPython's ports for a computer.
_DESKTOPS = ("linux", "win32", "darwin")

#: SSDP's multicast group and port.
GROUP = "239.255.255.250"
PORT = 1900
#: How long, in seconds, a computer keeps an entry it hasn't heard from.
MAX_AGE = 180
#: How often, in milliseconds, the service says each entry is still there.
ANNOUNCE_MS = 60_000
#: How often, in milliseconds, the service reads questions.
POLL_MS = 100
# Per-tick limits so an M-SEARCH burst answers across ticks without stalling the scheduler.
_POLL_MAX_SEARCH = 2
_POLL_MAX_RX = 16
_POLL_BUDGET_MS = 20
_UNSET = object()
#: The header that carries an entry's name in each answer, so a search
#: lists names without fetching each description. `search` gives it as
#: ``found["name.omnipython.org"]``.
NAME_HEADER = "NAME.OMNIPYTHON.ORG"

_SERVER = "%s/%s UPnP/1.0 OmniPython/1" % (sys.implementation.name, ".".join(str(n) for n in sys.implementation.version[:2]))
_CP = sys.implementation.name == "circuitpython"

if hasattr(time, "ticks_ms"):
    _now_ms = time.ticks_ms
    _since = time.ticks_diff
else:  # CPython and CircuitPython

    def _now_ms():
        return int(time.monotonic() * 1000)

    def _since(a, b):
        return a - b


def device_type(kind):
    """The UPnP device type for *kind*: ``"board"`` is ``urn:omnipython-org:device:board:1``."""
    return kind if kind.startswith("urn:") else "urn:omnipython-org:device:%s:1" % kind


# -- sockets on every port --------------------------------------------------


def _ip(addr):
    """The IPv4 address in *addr*: a ``(host, port)`` tuple, or MicroPython's raw sockaddr bytes."""
    if isinstance(addr, tuple):
        return addr[0]
    if isinstance(addr, (bytes, bytearray)) and len(addr) >= 8:
        return "%d.%d.%d.%d" % (addr[4], addr[5], addr[6], addr[7])
    return None


def _sockaddr(pool, host, port):
    """*host* and *port* as this port's sockets take them: unix MicroPython wants getaddrinfo's form."""
    return pool.getaddrinfo(host, port)[0][-1]


def _quad(ip):
    return bytes(int(x) for x in ip.split("."))


def _routed_address():
    """The address a computer sends from by default, or None on a board or when it can't tell."""
    if sys.implementation.name != "cpython":
        if sys.platform not in _DESKTOPS:
            return None
        # MicroPython on a computer: its sockets may have no getsockname,
        # and hostnet knows how to ask the system.
        try:
            import hostnet

            return hostnet.default_address()
        except (ImportError, NotImplementedError):
            return None
    pool = _pool()
    s = pool.socket(pool.AF_INET, pool.SOCK_DGRAM)
    try:
        # A documentation address (RFC 5737): connecting sends nothing.
        s.connect(("192.0.2.1", 9))
        ip = s.getsockname()[0]
        return None if ip.startswith("0.") else ip
    except OSError:
        return None
    finally:
        s.close()


def own_address():
    """This device's IPv4 address on its network, or None when it has none."""
    import boarddev

    if boarddev.has_role("wlan"):
        try:
            import network

            ip = network.WLAN(network.STA_IF).ifconfig()[0]
            if ip and ip != "0.0.0.0":
                return ip
        except (ImportError, AttributeError, OSError, RuntimeError):
            pass
    try:
        import network

        lan = getattr(network, "LAN", None)
        if lan is not None:
            ip = lan().ifconfig()[0]
            return ip if ip != "0.0.0.0" else None
    except (ImportError, AttributeError, OSError, ValueError, TypeError):
        # TypeError: an ESP32's network.LAN() can't be made without its
        # PHY settings, as on a board with Wi-Fi off and no Ethernet.
        pass
    if _CP:
        import wifi

        ip = wifi.radio.ipv4_address
        return str(ip) if ip is not None else None
    return _routed_address()


def _recv(s, buf):
    """``(bytes, address)`` of one datagram, the address as the socket gave it; raises OSError when none is waiting."""
    if hasattr(s, "recvfrom_into"):
        n, addr = s.recvfrom_into(buf)
        return bytes(buf[:n]), addr
    return s.recvfrom(len(buf))


def _headers(data):
    """``(first line, {lower-case name: value})`` of an SSDP message."""
    lines = data.decode().split("\r\n")
    h = {}
    for line in lines[1:]:
        i = line.find(":")
        if i > 0:
            h[line[:i].strip().lower()] = line[i + 1 :].strip()
    return lines[0], h


def _msearch_header(data, low, name, prefix):
    """Value bytes for header *name* in *data* (*low* is ``data.lower()``), or None."""
    i = low.find(prefix)
    if i >= 0:
        start = i + len(prefix)
    else:
        start = -1
        pos = low.find(b"\r\n")
        while pos >= 0:
            end = low.find(b"\r\n", pos + 2)
            line = low[pos + 2 :] if end < 0 else low[pos + 2 : end]
            colon = line.find(b":")
            if colon > 0 and line[:colon].strip() == name:
                start = pos + 2 + colon + 1
                break
            pos = end
        if start < 0:
            return None
    end = low.find(b"\r\n", start)
    raw = data[start:] if end < 0 else data[start:end]
    return raw.strip()


def _msearch_st(data):
    """The ST string from an M-SEARCH datagram, or None when MAN or ST is missing."""
    low = data.lower()
    man = _msearch_header(data, low, b"man", b"\r\nman:")
    if man is None or man.strip(b'"') != b"ssdp:discover":
        return None
    st = _msearch_header(data, low, b"st", b"\r\nst:")
    if st is None:
        return None
    try:
        return st.decode()
    except UnicodeError:
        return None


# -- search -------------------------------------------------------------------


class Search:
    """An SSDP question you send and read the answers to without blocking.

    `search` is the blocking way. Use this one from a timer: call `send`,
    then `read` on later ticks, and `close` when done.

    Args:
        st (str): What to ask for: ``"ssdp:all"`` (everything),
            ``"upnp:rootdevice"``, a device type, or a ``uuid:``.
        mx (int): The most seconds an answer may wait. Default 1.
        sock (object): A UDP socket to use instead of making one, for a test.
    """

    def __init__(self, st="ssdp:all", mx=1, sock=None):
        self.st = st
        self.mx = mx
        self._buf = bytearray(1536)
        if sock is not None:
            self._sock = sock
            self._dest = (GROUP, PORT)
            return
        pool = _pool()
        s = pool.socket(pool.AF_INET, pool.SOCK_DGRAM)
        src = _routed_address()
        if src:
            # On a computer, ask from the routed address: the default may
            # be a virtual adapter's (WSL's, a VPN's). MicroPython's
            # Windows socket has no IP_MULTICAST_IF and its unix one names
            # neither option, so there binding to the address does it alone.
            level = getattr(pool, "IPPROTO_IP", 0)
            if hasattr(pool, "IP_MULTICAST_IF"):
                s.setsockopt(level, pool.IP_MULTICAST_IF, _quad(src))
            if hasattr(pool, "IP_MULTICAST_TTL"):
                s.setsockopt(level, pool.IP_MULTICAST_TTL, 2)
            s.bind(_sockaddr(pool, src, 0))
        s.setblocking(False)
        self._sock = s
        self._dest = _sockaddr(pool, GROUP, PORT)

    def send(self):
        """Ask the network."""
        msg = 'M-SEARCH * HTTP/1.1\r\nHOST: %s:%d\r\nMAN: "ssdp:discover"\r\nMX: %d\r\nST: %s\r\n\r\n' % (GROUP, PORT, self.mx, self.st)
        self._sock.sendto(msg.encode(), self._dest)

    def read(self):
        """The answers waiting now, as dicts (see `search`); an empty list when there are none."""
        out = []
        while True:
            try:
                data, addr = _recv(self._sock, self._buf)
            except OSError:
                break
            if not data:
                break
            try:
                first, h = _headers(data)
            except (UnicodeError, ValueError):
                continue
            if not first.startswith("HTTP/1.1 200"):
                continue
            h["host"] = _ip(addr)
            out.append(h)
        return out

    def close(self):
        """Close the socket."""
        if self._sock is not None:
            self._sock.close()
            self._sock = None


def search(st=None, kind=None, seconds=2.0):
    """Ask the network what's there and wait *seconds* for the answers.

    It blocks for *seconds*, so run it on a worker in an app.

    Args:
        st (str): What to ask for, as `Search` takes it. Default
            ``"ssdp:all"``, or *kind*'s device type when *kind* is given.
        kind (str): A kind passed to `advertise` (``"board"``,
            ``"display"``), to find only those.
        seconds (float): How long to listen. Default 2.

    Returns:
        list: One dict for each device and type that answered, with the
        answer's headers under lower-case names (``location``, ``st``,
        ``usn``, ``server``) and ``host``, the address it answered from.
    """
    if st is None:
        st = device_type(kind) if kind else "ssdp:all"
    q = Search(st, mx=max(1, int(seconds) - 1) if seconds >= 2 else 1)
    found = []
    seen = set()
    try:
        q.send()
        start = _now_ms()
        sent = 1
        while True:
            gone = _since(_now_ms(), start) / 1000
            if gone >= seconds:
                break
            if sent == 1 and gone >= 0.3:
                q.send()  # once more: UDP can drop the first
                sent = 2
            for h in q.read():
                key = (h.get("usn"), h.get("st"), h["host"])
                if key not in seen:
                    seen.add(key)
                    found.append(h)
            time.sleep(0.05)
    finally:
        q.close()
    return found


# -- advertising --------------------------------------------------------------


def _uid():
    """Bytes that tell this device from others, the same at every boot."""
    try:
        import machine

        return machine.unique_id()
    except (ImportError, AttributeError):
        pass
    try:
        import microcontroller

        return bytes(microcontroller.cpu.uid)
    except (ImportError, AttributeError):
        pass
    try:
        import uuid
    except ImportError:
        return _computer_id()
    return uuid.getnode().to_bytes(6, "big")


def _computer_id():
    """The computer's lasting id, for MicroPython on a computer: its machine
    id where the system keeps one, else its name."""
    for path in ("/etc/machine-id", "/var/lib/dbus/machine-id", "/proc/sys/kernel/hostname", "/etc/hostname"):
        try:
            with open(path) as f:
                text = f.read().strip()
        except OSError:
            continue
        if text:
            return text.encode()
    try:
        import os

        text = os.getenv("COMPUTERNAME") or os.getenv("HOSTNAME")  # Windows names itself here
    except (ImportError, AttributeError):
        text = None
    if not text:
        raise OSError("ssdp needs an id for this device, and found no machine.unique_id, machine id or computer name")
    return text.encode()


def _uuid_for(*parts):
    """A UUID made from *parts* and this device's id, so an entry keeps it from boot to boot."""
    data = _uid()
    for p in parts:
        data += b"\x00" + p.encode()
    words = []
    for seed in (0xCBF29CE484222325, 0x84222325CBF29CE4):  # FNV-1a, twice
        h = seed
        for b in data:
            h = ((h ^ b) * 0x100000001B3) & 0xFFFFFFFFFFFFFFFF
        words.append("%016x" % h)
    x = words[0] + words[1]
    return "%s-%s-%s-%s-%s" % (x[:8], x[8:12], x[12:16], x[16:20], x[20:32])


def _one_line(text):
    return str(text).replace("\r", " ").replace("\n", " ")


def _esc(text):
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


class Entry:
    """One thing a board shows in the Network folder. `advertise` makes these.

    Attributes:
        name (str): The name shown.
        kind (str): What it is, as given to `advertise`.
        type (str): Its UPnP device type.
        uuid (str): Its UUID, the same at every boot.
        url (str): The page a double click opens, or None.
        path (str): Where its description is served.
    """

    def __init__(self, service, name, url, kind, port, path, model, uuid, headers=None, listed=True):
        self._service = service
        self.headers = dict(headers or {})
        self.listed = listed
        self.name = name
        self.kind = kind
        self.type = device_type(kind)
        self.uuid = uuid or _uuid_for(kind, name)
        self.url = url
        self.model = model
        self.port = port
        self.path = path if port is not None else "/ssdp/%s.xml" % self.uuid

    def _absolute(self, url, host):
        if url and url[0] in "/:":
            return "http://%s%s" % (host, url)
        return url

    def location(self, host=None):
        """The URL of this entry's description, on *host* (default this device's address)."""
        host = host or own_address()
        port = self.port if self.port is not None else self._web_port()
        return "http://%s%s%s" % (host, "" if port == 80 else ":%d" % port, self.path)

    def _web_port(self):
        import httpserver

        srv = httpserver.server()
        return srv.port if srv is not None else httpserver.PORT

    def description(self, host=None):
        """The UPnP description XML that `location` serves, as bytes."""
        host = host or own_address()
        url = self._absolute(self.url, host)
        model = self.model or self.kind
        return (
            '<?xml version="1.0"?>\r\n'
            '<root xmlns="urn:schemas-upnp-org:device-1-0">'
            "<specVersion><major>1</major><minor>0</minor></specVersion>"
            "<device>"
            "<deviceType>%s</deviceType>"
            "<friendlyName>%s</friendlyName>"
            "<manufacturer>OmniPython</manufacturer>"
            "<manufacturerURL>https://omnipython.org/</manufacturerURL>"
            "<modelName>%s</modelName>"
            "<UDN>uuid:%s</UDN>"
            "%s"
            "</device></root>\r\n"
            % (_esc(self.type), _esc(self.name), _esc(model), self.uuid, "<presentationURL>%s</presentationURL>" % _esc(url) if url else "")
        ).encode()

    def _extra(self):
        """The headers every answer and announcement of this entry carries: its name, then *headers*."""
        lines = ["%s: %s\r\n" % (NAME_HEADER, _one_line(self.name))]
        for k, v in self.headers.items():
            lines.append("%s: %s\r\n" % (k, _one_line(v)))
        return "".join(lines)

    def _targets(self, st):
        """``(ST, USN)`` pairs that answer a search for *st*."""
        uid = "uuid:" + self.uuid
        every_one = (("upnp:rootdevice", uid + "::upnp:rootdevice"), (uid, uid), (self.type, uid + "::" + self.type))
        if not self.listed:
            # Only a search for this kind, or this entry, finds it: the
            # Network folder asks for everything and never sees it.
            every_one = every_one[1:]
            if st in ("ssdp:all", "upnp:rootdevice"):
                return ()
        if st == "ssdp:all":
            return every_one
        for pair in every_one:
            if pair[0] == st:
                return (pair,)
        return ()

    def announce(self):
        """Say this entry is here, as when it starts: after a reconnect, say."""
        if self._service is not None:
            self._service.notify(self, "ssdp:alive")

    def withdraw(self):
        """Take this entry off the network now; the service stops with the last one."""
        if self._service is not None:
            self._service.remove(self)
            self._service = None

    @property
    def advertised(self):
        """True until `withdraw`."""
        return self._service is not None


class _Service:
    # The one socket on UDP 1900 and the timer that runs it.

    def __init__(self):
        pool = _pool()
        if _CP or not hasattr(pool, "IP_ADD_MEMBERSHIP"):
            raise OSError("ssdp can't advertise here: this port's sockets can't join a multicast group")
        s = pool.socket(pool.AF_INET, pool.SOCK_DGRAM)
        try:
            s.setsockopt(pool.SOL_SOCKET, pool.SO_REUSEADDR, 1)
        except (OSError, AttributeError):
            pass
        src = _routed_address()
        s.bind(_sockaddr(pool, "0.0.0.0", PORT))
        # IPPROTO_IP is 0 everywhere; unix MicroPython doesn't name it.
        s.setsockopt(getattr(pool, "IPPROTO_IP", 0), pool.IP_ADD_MEMBERSHIP, _quad(GROUP) + _quad(src or "0.0.0.0"))
        if src and hasattr(pool, "IP_MULTICAST_IF"):
            s.setsockopt(getattr(pool, "IPPROTO_IP", 0), pool.IP_MULTICAST_IF, _quad(src))
        s.setblocking(False)
        self._sock = s
        self._dest = _sockaddr(pool, GROUP, PORT)
        self._buf = bytearray(1536)
        self._web = None
        self.entries = []
        self._last_announce = _now_ms()
        self._timer = every(POLL_MS, self._poll, name="ssdp")

    def add(self, entry):
        self.entries.append(entry)
        if entry.port is None and self._web is None:
            import httpserver

            # Every description the board serves, on its one web server.
            self._web = httpserver.route("/ssdp", _describe)
        for _ in range(2):
            self.notify(entry, "ssdp:alive")

    def remove(self, entry):
        if entry in self.entries:
            self.entries.remove(entry)
            for _ in range(2):
                self.notify(entry, "ssdp:byebye")
        if not self.entries:
            self.close()

    def notify(self, entry, nts):
        host = own_address()
        if host is None:
            return  # off the network: nobody to tell
        loc = "" if nts == "ssdp:byebye" else "CACHE-CONTROL: max-age=%d\r\nLOCATION: %s\r\n%s" % (MAX_AGE, entry.location(host), entry._extra())
        for nt, usn in entry._targets("ssdp:all") if entry.listed else entry._targets(entry.type):
            msg = "NOTIFY * HTTP/1.1\r\nHOST: %s:%d\r\n%sNT: %s\r\nNTS: %s\r\nSERVER: %s\r\nUSN: %s\r\n\r\n" % (GROUP, PORT, loc, nt, nts, _SERVER, usn)
            try:
                self._sock.sendto(msg.encode(), self._dest)
            except OSError:
                return

    def _answer(self, st, to, host=_UNSET):
        for entry in self.entries:
            targets = entry._targets(st)
            if not targets:
                continue
            if host is _UNSET:
                host = own_address()
            if host is None:
                return None
            loc = entry.location(host)
            extra = entry._extra()
            for t, usn in targets:
                msg = "HTTP/1.1 200 OK\r\nCACHE-CONTROL: max-age=%d\r\nEXT:\r\nLOCATION: %s\r\n%sSERVER: %s\r\nST: %s\r\nUSN: %s\r\n\r\n" % (
                    MAX_AGE,
                    loc,
                    extra,
                    _SERVER,
                    t,
                    usn,
                )
                try:
                    self._sock.sendto(msg.encode(), to)
                except OSError:
                    return host
        return host

    def _poll(self, _timer=None):
        start = _now_ms()
        msearch = 0
        host = _UNSET
        for _ in range(_POLL_MAX_RX):
            try:
                data, addr = _recv(self._sock, self._buf)
            except OSError:
                break
            if data[:8] == b"M-SEARCH":
                msearch += 1
                st = _msearch_st(data)
                if st is not None:
                    host = self._answer(st, addr, host)
                if msearch >= _POLL_MAX_SEARCH:
                    break
            if _since(_now_ms(), start) >= _POLL_BUDGET_MS:
                break
        now = _now_ms()
        if _since(now, start) < _POLL_BUDGET_MS and _since(now, self._last_announce) >= ANNOUNCE_MS:
            self._last_announce = now
            for entry in self.entries:
                self.notify(entry, "ssdp:alive")

    def close(self):
        global _service
        if self._timer is not None:
            self._timer.deinit()
            self._timer = None
        if self._web is not None:
            self._web.remove()
            self._web = None
        if self._sock is not None:
            self._sock.close()
            self._sock = None
        if _service is self:
            _service = None


_service = None


def _describe(req):
    # The board's web server asks for /ssdp/<uuid>.xml.
    for entry in entries():
        if entry.port is None and entry.path == req.path:
            req.reply(entry.description(req.host), type="text/xml; charset=utf-8")
            return
    req.reply(b"", 404, None)


def advertise(name, url=None, kind="board", *, port=None, path="/description.xml", model=None, uuid=None, headers=None, listed=True):
    """Show *name* in the Network folder of computers on this network.

    Starts the board's SSDP service the first time. A computer lists the
    entry within seconds, and lists it until `Entry.withdraw`, or for
    `MAX_AGE` seconds after the board goes quiet.

    Args:
        name (str): The name shown.
        url (str): The page a double click opens. One that starts with
            ``/`` or ``:`` is on this board, at whatever address it has
            then (``":8266/"``). Default None: no page.
        kind (str): What it is, a short word (``"board"``, ``"display"``)
            that `search` can look for, or a full UPnP device type.
        port (int): The port of your own HTTP server, which answers ``GET``
            *path* with `Entry.description`. Default None: the board's web
            server (`httpserver`) serves it.
        path (str): Where your server serves the description. Default
            ``/description.xml``.
        model (str): The model shown in the entry's properties. Default
            *kind*.
        uuid (str): The entry's UUID. Default one made from *kind*, *name*
            and the board's id, the same at every boot.
        headers (dict): More headers for every answer and announcement,
            such as ``{"PORT.MEDIALINK.OMNIPYTHON.ORG": "47800"}``, so a
            `search` learns them without fetching the description. Each
            answer already carries the name, as `NAME_HEADER`.
        listed (bool): Show in the Network folder. Default True. False
            keeps the entry for `search` by its kind alone, for a peer
            other boards find but nobody opens.

    Returns:
        Entry: The entry; `Entry.withdraw` takes it off the network.

    Raises:
        OSError: Where sockets can't join a multicast group (CircuitPython),
            or UDP port 1900 is taken.
    """
    global _service
    if _service is None:
        _service = _Service()
    entry = Entry(_service, name, url, kind, port, path, model, uuid, headers, listed)
    _service.add(entry)
    return entry


def entries():
    """The entries advertised now."""
    return list(_service.entries) if _service is not None else []
