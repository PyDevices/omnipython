# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Rokus and DLNA renderers on the network, what an ESP32-P4 casts to, and a
browser mirror of this board's screen, as endpointkit ``cast.target`` endpoints.

`Mirror` (`register_mirror`) is the browser: choosing it starts the mirror,
behind the board's WebREPL password. `Receivers` (`register_receivers`) is
what a P4's castio sends to: Miracast receivers, and the board's own HLS and
RTSP streams. `Renderers` (`register_renderers`) is the DLNA renderers:
TVs and speakers that play a URL they're given, through `castdisplay.dlna`.
The rest of this page is the Rokus.

Register the provider and keep calling `endpointkit.poll`; each Roku that
answers appears with its own name::

    import endpointkit
    from castdisplay import endpoints

    endpoints.register()
    ...                                   # endpointkit.poll() from a timer
    tv = endpointkit.selected("cast.target")
    if tv:
        RokuScreen(tv[0].caps["host"]).cast(fb)

The provider asks with SSDP (``roku:ecp``, through `omnipython.ssdp.Search`) every
``rescan_ms`` and reads the answers without blocking. It asks each new Roku for its name once, with a
short HTTP request, and keeps an endpoint until it misses ``MISSES`` rounds
in a row. An endpoint's id holds the Roku's serial number, from the SSDP
answer itself, so a saved choice finds the TV again when its address
changes. Pass ``ask`` to choose which Rokus are asked for their names; the
rest are listed as "Roku at <address>". ``caps`` hold ``host``,
``model`` and ``type`` (``"roku"``). Choosing a target starts nothing: the
program that casts reads the choice.
"""

import socket
import time

import endpointkit
from omnipython import ssdp

from . import dlna

#: How often, in milliseconds, the provider asks the network again.
RESCAN_MS = 10000
#: How many rounds a Roku may miss before its endpoint goes.
MISSES = 3


_ticks_ms = getattr(time, "ticks_ms", None)
_ticks_diff = getattr(time, "ticks_diff", None)
if _ticks_ms is None:

    def _ticks_ms():
        return int(time.monotonic() * 1000)

    def _ticks_diff(a, b):
        return a - b


def _tag(xml, tag):
    a = xml.find(b"<" + tag + b">")
    if a < 0:
        return None
    a += len(tag) + 2
    b = xml.find(b"</" + tag + b">", a)
    return xml[a:b].decode() if b > a else None


def device_info(host, timeout=1.5):
    """``{serial, name, model}`` from the Roku at *host*; raises OSError when it doesn't answer."""
    addr = socket.getaddrinfo(host, 8060)[0][-1]
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.settimeout(timeout)
        s.connect(addr)
        s.send(b"GET /query/device-info HTTP/1.0\r\nHost: %s:8060\r\n\r\n" % host.encode())
        body = b""
        while True:
            chunk = s.recv(1024)
            if not chunk:
                break
            body += chunk
    finally:
        s.close()
    return {
        "serial": _tag(body, b"serial-number") or host,
        "name": _tag(body, b"user-device-name") or _tag(body, b"friendly-device-name") or host,
        "model": _tag(body, b"friendly-model-name") or _tag(body, b"model-name") or "",
    }


def _parse(answer):
    """``(host, serial)`` from an SSDP answer (a dict from `omnipython.ssdp.Search.read`); either may be None."""
    host = serial = None
    url = answer.get("location")
    if url:
        host = url.split("//", 1)[-1].split("/", 1)[0].split(":")[0]
    usn = answer.get("usn", "")
    if usn.startswith("uuid:roku:ecp:"):
        serial = usn[14:]
    return host, serial


class Rokus(endpointkit.Provider):
    """Rokus that answer SSDP on the local network.

    Args:
        rescan_ms (int): how often to ask the network again.
        info (callable): ``info(host)`` returning ``{serial, name, model}``,
            to stand in for the network in a test.
        ask (callable): ``ask(host)`` says whether to ask that Roku for its
            name; every Roku is asked when None.
        sock (object): a UDP socket to use instead of making one, for a test.
    """

    kind = "cast.target"
    name = "roku"

    def __init__(self, rescan_ms=RESCAN_MS, info=None, sock=None, ask=None):
        endpointkit.Provider.__init__(self)
        self.rescan_ms = rescan_ms
        self._info = info or device_info
        self._sock = sock
        self._q = None
        self._ask = ask
        self._known = {}  # key (a Roku's host, a renderer's description URL) -> {serial, name, model, host, misses, heard}
        self._order = []  # keys in the order they answered first; MicroPython's dicts keep none
        self._last = None

    #: What the provider asks the network for.
    st = "roku:ecp"

    def _question(self):
        if self._q is None:
            self._q = ssdp.Search(self.st, mx=2, sock=self._sock)
        return self._q

    def _search(self):
        self._last = _ticks_ms()
        for d in self._known.values():
            d["misses"] = 0 if d["heard"] else d["misses"] + 1
            d["heard"] = False
        try:
            self._question().send()
        except OSError as exc:
            print("castdisplay.endpoints: can't search the network: %s" % exc)

    def _entry(self, key, d):
        label = ("Roku %s" if d["name"].startswith("at ") else "Roku: %s") % d["name"]
        return self.endpoint(d["serial"], label, caps={"host": key, "model": d["model"], "type": "roku"})

    def _parse(self, answer):
        return _parse(answer)

    def _host(self, key):
        return key

    def _list(self):
        return [self._entry(k, self._known[k]) for k in self._order if self._known[k]["misses"] < MISSES]

    def scan(self):
        self._search()
        return self._list()

    def poll(self):
        before = [ep.id for ep in self._list()]
        if self._last is None or _ticks_diff(_ticks_ms(), self._last) >= self.rescan_ms:
            self._search()
        for answer in self._question().read():
            key, serial = self._parse(answer)
            if key is None:
                continue
            d = self._known.get(key)
            if d is None:
                host = self._host(key)
                d = {"serial": serial or key, "name": "at %s" % host, "model": "", "host": host}
                if self._ask is None or self._ask(host):
                    try:
                        d.update(self._info(key))
                    except (OSError, ValueError):
                        pass
                if serial:
                    d["serial"] = serial
                self._known[key] = d
                self._order.append(key)
            d["heard"] = True
            d["misses"] = 0
        found = self._list()
        return found if [ep.id for ep in found] != before else None

    def stop(self):
        if self._q is not None:
            self._q.close()
            self._q = None
        self._sock = None


_provider = []


def register(registry=None):
    """Register the Roku finder; registering again returns the one already registered."""
    if not _provider:
        _provider.append((registry or endpointkit.registry).register(Rokus()))
    return _provider[0]


# -- DLNA renderers ------------------------------------------------------------


def renderer_info(location):
    """``{serial, name, model}`` of the DLNA renderer described at *location*; raises OSError when it doesn't answer."""
    r = dlna.Renderer(location)
    return {"serial": r.udn, "name": r.name, "model": r.model}


def _parse_renderer(answer):
    """``(location, udn)`` from a renderer's SSDP answer; either may be None."""
    usn = answer.get("usn", "")
    udn = usn.split("::", 1)[0]
    return answer.get("location"), (udn[5:] if udn.startswith("uuid:") else None)


class Renderers(Rokus):
    """DLNA renderers that answer SSDP on the local network: TVs, speakers,
    Kodi, anything that plays a URL it's handed.

    It searches and keeps endpoints as `Rokus` does, and reads each new
    renderer's description once for its name. An endpoint's id holds the
    renderer's UDN, so a saved choice finds it again at a new address.
    ``caps`` hold ``host``, ``model``, ``type`` (``"dlna"``) and
    ``location``, the description's URL: ``dlna.Renderer(caps["location"])``
    plays on it. Choosing a target starts nothing: the program that casts
    reads the choice.

    Args:
        rescan_ms (int): how often to ask the network again.
        info (callable): ``info(location)`` returning ``{serial, name,
            model}``, to stand in for the network in a test.
        ask (callable): ``ask(host)`` says whether to read that renderer's
            description; every one is read when None.
        sock (object): a UDP socket to use instead of making one, for a test.
    """

    name = "dlna"
    st = dlna.MEDIA_RENDERER

    def __init__(self, rescan_ms=RESCAN_MS, info=None, sock=None, ask=None):
        Rokus.__init__(self, rescan_ms, info or renderer_info, sock, ask)

    def _parse(self, answer):
        return _parse_renderer(answer)

    def _host(self, key):
        try:
            return dlna._split(key)[0]
        except ValueError:
            return key

    def _entry(self, key, d):
        label = ("Renderer %s" if d["name"].startswith("at ") else "DLNA: %s") % d["name"]
        return self.endpoint(d["serial"], label, caps={"host": d["host"], "model": d["model"], "type": "dlna", "location": key})


_renderers = []


def register_renderers(registry=None):
    """Register the DLNA renderer finder; registering again returns the one already registered."""
    if not _renderers:
        _renderers.append((registry or endpointkit.registry).register(Renderers()))
    return _renderers[0]


# -- what castio sends to ------------------------------------------------------

#: The streams an ESP32-P4 serves itself, for a player to open: the endpoint's
#: id and label, the castio class that serves it, and its port.
STREAMS = (
    ("hls", "HLS from this board (VLC, a browser)", "Hls", 8090),
    ("rtsp", "RTSP from this board (VLC, ffplay)", "Rtsp", 8554),
)


class Receivers(endpointkit.Provider):
    """What an ESP32-P4's castio sends to, as ``cast.target`` endpoints.

    Two kinds of target. A Miracast receiver (a Roku's Screen mirroring, a
    Windows PC's Wireless Display app) gets the stream sent to it, through
    castio's ``Cast``. A stream from this board (castio's ``Hls`` and
    ``Rtsp``) is served for a player to open. Each one castio has is listed.

    It looks for nothing itself: a search costs a board time on every
    screen. It lists the receivers a casting program remembers in *keep*,
    and those the program finds while it runs and hands to `add`. ``caps``
    hold ``host``, ``model`` and ``type``, as a Roku's do: ``type`` is
    ``"roku"`` or ``"windows"`` for a receiver, ``"hls"`` or ``"rtsp"``
    for a stream, whose ``host`` is None and which has a ``port`` too.
    Choosing a target starts nothing: the program that casts reads the
    choice.

    Args:
        keep (str): a JSON file of remembered receivers,
            ``{"receivers": [{"name", "host", "kind"}, ...]}``, read at each
            scan. A missing file lists none.
        castio (module): castio, or a stand-in for a test; the firmware's
            when None.

    Raises:
        ImportError: there's no castio here (only an ESP32-P4 has it).
    """

    kind = "cast.target"
    name = "castio"

    def __init__(self, keep=None, castio=None):
        endpointkit.Provider.__init__(self)
        if castio is None:
            import castio
        self._castif = castio
        self.keep = keep
        self._found = []  # receivers handed to add, in the order they came
        self._dirty = False

    def _remembered(self):
        if not self.keep:
            return []
        try:
            import json

            with open(self.keep) as f:
                return [r for r in json.load(f).get("receivers", []) if r.get("host")]
        except (OSError, ValueError, AttributeError):
            return []

    def add(self, receivers):
        """List *receivers* too: dicts with ``name``, ``host`` and ``kind``.

        One already listed keeps its place, and takes the new name when the
        old one was only its address ("Computer at 192.0.2.7").
        """
        have = {r["host"]: r for r in self._found}
        for r in receivers:
            host = r.get("host")
            if not host:
                continue
            old = have.get(host)
            if old is None:
                new = {"name": r.get("name") or host, "host": host, "kind": r.get("kind") or "windows"}
                self._found.append(new)
                have[host] = new
                self._dirty = True
            elif old["name"].endswith(" at " + host) and not r.get("name", "").endswith(" at " + host):
                old["name"] = r["name"]
                self._dirty = True

    def scan(self):
        self._dirty = False
        out = []
        if hasattr(self._castif, "Cast"):
            seen = {}
            for r in self._found + self._remembered():
                if r["host"] in seen:
                    continue
                seen[r["host"]] = True
                out.append(self.endpoint(r["host"], r["name"], caps={"host": r["host"], "model": "", "type": r.get("kind") or "windows"}))
        for local, label, cls, port in STREAMS:
            if hasattr(self._castif, cls):
                out.append(self.endpoint(local, label, caps={"host": None, "model": "", "type": local, "port": port}))
        return out

    def poll(self):
        return self.scan() if self._dirty else None


_receivers = []


def register_receivers(registry=None, keep=None):
    """Register what castio sends to; registering again returns the one already registered.

    Raises ``ImportError`` where there's no castio (anything but an ESP32-P4).
    """
    if not _receivers:
        _receivers.append((registry or endpointkit.registry).register(Receivers(keep=keep)))
    return _receivers[0]


# -- sending to a chosen target -------------------------------------------------

#: The ``type`` of each target a board with castio sends a picture to.
SENDS = ("roku", "windows", "rtsp", "hls", "dlna")


class _Played:
    # A stream a DLNA renderer was told to play: closing it stops the
    # renderer, then the stream.
    def __init__(self, stream, renderer):
        self.stream = stream
        self.renderer = renderer

    def __getattr__(self, name):
        return getattr(self.stream, name)

    def close(self):
        try:
            self.renderer.stop()
        except OSError:
            pass
        self.stream.close()


def _on_renderer(caps, stream, title):
    renderer = dlna.Renderer(caps["location"])
    try:
        renderer.show(stream, title)
    except Exception:
        stream.close()
        raise
    return _Played(stream, renderer)


def _wake(caps):
    if caps.get("type") == "roku":
        try:
            from .roku_cast import RokuScreen

            RokuScreen(caps["host"]).on()  # wakes one in standby; one that's on ignores it
        except Exception:
            pass


def open_mirror(caps, display, name="PyDevices", fps=25, audio=None, log=None):
    """Start sending what *display* shows to the ``cast.target`` with *caps*.

    A Roku, a Miracast receiver and the board's RTSP stream get the picture
    scaled to 1280x720 (`mirror.mirror_scaled`); the board's HLS stream and a
    DLNA renderer get it as it is (`mirror.mirror_hls`), a few seconds behind.

    Args:
        caps (dict): The endpoint's ``caps``: its ``type`` is one of `SENDS`.
        display: The panel, a display whose ``framebuffers()`` names its frame.
        name (str): What the receiver lists the cast as.
        fps (int): Frames a second at most.
        audio: True carries the board's sound, on a Miracast receiver.
        log: Where the session's messages go; nowhere by default.

    Returns:
        The mirror: ``stats()`` and ``close()``, and ``url`` for a stream.

    Raises:
        ValueError: The target is of a type this can't send to.
        RuntimeError: There's no castio here.
    """
    from . import mirror

    kind = caps.get("type")
    if kind in ("roku", "windows"):
        _wake(caps)
        return mirror.mirror_scaled(display, caps["host"], kind=kind, fps=fps, name=name, audio=audio, log=log)
    if kind == "rtsp":
        return mirror.mirror_scaled(display, kind="rtsp", port=caps.get("port") or 8554, fps=fps, log=log)
    if kind in ("hls", "dlna"):
        stream = mirror.mirror_hls(display, fps=min(fps, 20), port=caps.get("port") or 8090, log=log or (lambda *a: None))
        return _on_renderer(caps, stream, name) if kind == "dlna" else stream
    raise ValueError("can't mirror to a %r target" % (kind,))


def open_cast(caps, width=1280, height=720, name="PyDevices", fps=20, bitrate=2_000_000, audio=None, log=None):
    """A display of its own, at *width* by *height*, that the ``cast.target``
    with *caps* shows: draw into it and nowhere else shows it.

    Args:
        caps (dict): The endpoint's ``caps``: its ``type`` is one of `SENDS`.
        width, height: The picture, multiples of 16.
        name (str): What the receiver lists the cast as.
        fps, bitrate: The stream's.
        audio: True carries the board's sound, on a Miracast receiver.
        log: Where the session's messages go; nowhere by default.

    Returns:
        The display: a `CastDisplay`, `HlsDisplay` or `RtspDisplay`. Its
        frame is ``_buf``, and ``show()`` says a frame is finished.

    Raises:
        ValueError: The target is of a type this can't send to.
    """
    kind = caps.get("type")
    quiet = log or (lambda *a: None)
    if kind in ("roku", "windows"):
        from .cast_display import CastDisplay

        _wake(caps)
        return CastDisplay(caps["host"], width, height, kind=kind, fps=fps, bitrate=bitrate, name=name, audio=audio, log=log)
    if kind == "rtsp":
        from .rtsp_display import RtspDisplay

        return RtspDisplay(width=width, height=height, fps=fps, bitrate=bitrate, port=caps.get("port") or 8554, log=quiet)
    if kind in ("hls", "dlna"):
        from .hls_display import HlsDisplay

        sink = HlsDisplay(tv=None, width=width, height=height, fps=fps, bitrate=bitrate, port=caps.get("port") or 8090, log=quiet)
        return _on_renderer(caps, sink, name) if kind == "dlna" else sink
    raise ValueError("can't cast to a %r target" % (kind,))


# -- the browser mirror -------------------------------------------------------

_LV_KEYS = {8: "BACKSPACE", 9: "NEXT", 13: "ENTER", 27: "ESC", 127: "DEL"}
_LV_NAMED = {"K_UP": "UP", "K_DOWN": "DOWN", "K_LEFT": "LEFT", "K_RIGHT": "RIGHT", "K_HOME": "HOME", "K_END": "END"}


class _Input:
    # The browser's pointer as an LVGL pointer input, and its keys typed
    # through push_key, read each time LVGL reads the pointer.

    def __init__(self, server, push_key):
        from omnipython import keys
        import lvgl as lv

        self._lv = lv
        self._server = server
        self._push = push_key
        self._pos = (0, 0)
        self._down = False
        self._pending = []
        self._named = {}
        for name, lvname in _LV_NAMED.items():
            if hasattr(keys, name):
                self._named[getattr(keys, name)] = getattr(lv.KEY, lvname)
        self._shift = keys.KMOD_SHIFT
        self._caps = keys.KMOD_CAPS
        self.indev = lv.indev_create()
        self.indev.set_type(lv.INDEV_TYPE.POINTER)
        self.indev.set_read_cb(self._read)

    def _key(self, e):
        code = e.key
        lv = self._lv
        if code in _LV_KEYS:
            return getattr(lv.KEY, _LV_KEYS[code])
        if code in self._named:
            return self._named[code]
        if 32 <= code < 127:
            ch = chr(code)
            if ch.isalpha() and bool(e.mod & self._shift) != bool(e.mod & self._caps):
                ch = ch.upper()
            return ch
        return None

    def _read(self, indev, data):
        from omnipython import events

        # One button change a read: a quick click's press and release can
        # arrive together, and LVGL has to see the press to click. What is
        # left waits for the next read.
        pending = self._pending
        pending.extend(self._server.read())
        i = 0
        while i < len(pending):
            e = pending[i]
            i += 1
            t = e.type
            if t in (events.MOUSEBUTTONDOWN, events.MOUSEBUTTONUP) and e.button == 1:
                self._pos = e.pos
                down = t == events.MOUSEBUTTONDOWN
                if down != self._down:
                    self._down = down
                    break
            elif t == events.MOUSEMOTION:
                self._pos = e.pos
            elif t == events.KEYDOWN and self._push is not None:
                key = self._key(e)
                if key is not None:
                    self._push(key)
        del pending[:i]
        data.point.x = self._pos[0]
        data.point.y = self._pos[1]
        data.state = self._lv.INDEV_STATE.PRESSED if self._down else self._lv.INDEV_STATE.RELEASED

    def close(self):
        self.indev.delete()


class Mirror(endpointkit.Provider):
    """This board's screen in a browser, as a ``cast.target`` endpoint.

    Choosing it starts the mirror (`displaydev.remotedisplay.mirror`): the
    browser at the endpoint's ``caps["url"]`` shows the screen and drives
    the app, once it gives the board's WebREPL password (``PASS`` in
    ``webrepl_cfg.py``). Letting it go stops the mirror. A board with no
    WebREPL password lists the endpoint as unavailable, and it never runs
    open. The choice isn't saved, so the mirror is off after a restart.

    Args:
        display: The display to mirror; ``board_config.display_drv`` by
            default. One without ``framebuffers()`` lists no endpoint, and
            nor does a `RemoteDisplay`, which is in the browser already.
        push_key (callable): Types a key the browser sends: a character, or
            an LVGL key code. ``appkit.keys.push`` in the Shell. Keys are
            dropped without one.
        port (int): The port the page is served on. Default 80.
        password (str): The password to ask for, in place of WebREPL's.

    Attributes:
        server: The running `RemoteServer`, or None.
    """

    kind = "cast.target"
    name = "mirror"
    remember = False

    def __init__(self, display=None, push_key=None, port=80, password=None):
        endpointkit.Provider.__init__(self)
        self._display_drv = display
        self._push_key = push_key
        self.port = port
        self._given = password
        self.server = None
        self._input = None
        self._viewing = False
        self._shown = None

    def _display(self):
        if self._display_drv is None:
            import sys

            bc = sys.modules.get("board_config")
            if bc is None:
                import board_config as bc
            self._display_drv = getattr(bc, "display_drv", None)
        return self._display_drv

    def _password(self):
        if self._given:
            return self._given
        try:
            import webrepl_cfg
        except ImportError:
            return None
        return getattr(webrepl_cfg, "PASS", None) or None

    def _list(self):
        d = self._display()
        if d is None or not hasattr(d, "framebuffers") or d.framebuffers() is None:
            return []
        if hasattr(getattr(d, "server", None), "note"):
            return []  # a RemoteDisplay: already in the browser
        if not self._password():
            return [self.endpoint("browser", "Mirror to a browser", endpointkit.UNAVAILABLE,
                                  caps={"why": "Set a WebREPL password to mirror this screen"})]
        url = self.server.url if self.server is not None else None
        state = endpointkit.CONNECTED if self.server is not None else endpointkit.AVAILABLE
        return [self.endpoint("browser", "Mirror to a browser", state,
                              caps={"url": url, "viewing": self._viewing})]

    def scan(self):
        self._shown = (self.server is not None, self._viewing)
        return self._list()

    def poll(self):
        # Report a start, a stop, and a browser coming or going.
        self._viewing = self.server is not None and self.server.connected
        now = (self.server is not None, self._viewing)
        if now != self._shown:
            self._shown = now
            return self._list()
        return None

    def apply(self, endpoint, chosen):
        if not chosen:
            self._close()
            return
        if self.server is not None:
            return
        password = self._password()
        if not password:
            raise ValueError("Set a WebREPL password first: the mirror asks for it")
        from displaydev.remotedisplay import mirror

        try:
            self.server = mirror(self._display(), port=self.port, password=password)
        except OSError:
            raise ValueError("Port %d is in use" % self.port)
        try:
            self._input = _Input(self.server, self._push_key)
        except ImportError:
            self._input = None  # no LVGL: the program reads server.read() itself
        self._viewing = False

    def _close(self):
        if self._input is not None:
            self._input.close()
            self._input = None
        if self.server is not None:
            self.server.close()
            self.server = None
        self._viewing = False

    def stop(self):
        self._close()


_mirror = []


def register_mirror(registry=None, **kwargs):
    """Register the browser mirror; registering again returns the one already registered.

    Takes `Mirror`'s arguments (``push_key=appkit.keys.push`` in the Shell).
    """
    if not _mirror:
        _mirror.append((registry or endpointkit.registry).register(Mirror(**kwargs)))
    return _mirror[0]
