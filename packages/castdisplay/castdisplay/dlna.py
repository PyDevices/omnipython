# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Play a video, a song or a live screen on a TV or speaker that's a DLNA renderer.

A DLNA renderer (UPnP's MediaRenderer) plays what it's handed a link to: a
smart TV, a networked speaker, Kodi, gmrender-resurrect. It fetches the
media itself, over HTTP, so you give it a URL, not frames::

    from castdisplay import dlna

    tv = dlna.find()[0]
    tv.play("http://192.0.2.20:8000/clip.mp4", title="Clip")
    tv.set_volume(30)
    ...
    tv.stop()

`Renderer.show` plays a live screen: an `HlsDisplay` serves what an app
draws as HLS, and the renderer opens its URL. That's about ten seconds
behind, so it's for things you watch (a clock, a dashboard, a camera), not
drive. Whether a renderer plays HLS is up to the renderer; every one plays
MP4 and MP3 files.

`find` asks the network with SSDP (`omnipython.ssdp.search`) and reads each answer's
description. Everything here is sockets and string searches, so it runs on
CPython, on MicroPython on a computer, and on a board with Wi-Fi.
"""

import socket
import time

from omnipython import ssdp

#: The SSDP search target a renderer answers.
MEDIA_RENDERER = "urn:schemas-upnp-org:device:MediaRenderer:1"
#: UPnP's service types for playing and for volume.
AV_TRANSPORT = "urn:schemas-upnp-org:service:AVTransport:1"
RENDERING_CONTROL = "urn:schemas-upnp-org:service:RenderingControl:1"
#: The content type HLS playlists are served as.
HLS = "application/vnd.apple.mpegurl"

_MIME = {
    "mp4": "video/mp4",
    "m4v": "video/mp4",
    "mkv": "video/x-matroska",
    "webm": "video/webm",
    "ts": "video/mp2t",
    "m3u8": HLS,
    "mp3": "audio/mpeg",
    "m4a": "audio/mp4",
    "aac": "audio/aac",
    "flac": "audio/flac",
    "wav": "audio/wav",
    "ogg": "audio/ogg",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
}

_ESC = (("&", "&amp;"), ("<", "&lt;"), (">", "&gt;"), ('"', "&quot;"))
# Unescaped in the other order, so "&amp;lt;" stays "&lt;". MicroPython has no
# reversed slices of a tuple.
_UNESC = (("'", "&apos;"), ('"', "&quot;"), (">", "&gt;"), ("<", "&lt;"), ("&", "&amp;"))


def _esc(text):
    for a, b in _ESC:
        text = text.replace(a, b)
    return text


def _unesc(text):
    for a, b in _UNESC:
        text = text.replace(b, a)
    return text


def _tag(xml, tag):
    """The text of the first ``<tag>`` in *xml*, unescaped, or None.

    A prefixed tag (``<u:tag>``) is found too, since devices differ on that.
    """
    i = xml.find("<%s>" % tag)
    if i < 0:
        i = xml.find(":%s>" % tag)
        if i < 0 or xml.rfind("<", 0, i) < xml.rfind(">", 0, i) or xml[xml.rfind("<", 0, i) + 1] == "/":
            return None
    i = xml.find(">", i) + 1
    j = xml.find("</", i)
    return _unesc(xml[i:j].strip()) if j >= i else None


def mime_for(url):
    """The content type a renderer is told *url* holds, from its extension.

    An unknown extension is ``video/mp4``, which most renderers try anyway.
    """
    ext = url.split("?", 1)[0].rsplit(".", 1)[-1].lower()
    return _MIME.get(ext, "video/mp4")


def seconds(text):
    """The seconds in a UPnP time, ``"H:MM:SS"`` or ``"H:MM:SS.fff"``; 0
    for ``"NOT_IMPLEMENTED"``, an empty one or None."""
    total = 0
    try:
        for part in (text or "").split(":"):
            total = total * 60 + float(part)
    except ValueError:
        return 0
    return int(total)


def didl(url, title="", mime=None):
    """DIDL-Lite metadata for *url*: the title a renderer shows, and what it's about to play."""
    mime = mime or mime_for(url)
    if mime.startswith("audio/"):
        kind = "audioItem.musicTrack"
    elif mime.startswith("image/"):
        kind = "imageItem.photo"
    else:
        kind = "videoItem"
    return (
        '<DIDL-Lite xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:upnp="urn:schemas-upnp-org:metadata-1-0/upnp/">'
        '<item id="0" parentID="-1" restricted="1"><dc:title>%s</dc:title><upnp:class>object.item.%s</upnp:class>'
        '<res protocolInfo="http-get:*:%s:*">%s</res></item></DIDL-Lite>'
    ) % (_esc(title or url.split("?", 1)[0].rsplit("/", 1)[-1]), kind, mime, _esc(url))


def _split(url):
    """``(host, port, path)`` of an ``http://`` URL."""
    if not url.startswith("http://"):
        raise ValueError("a renderer is reached over http://, not %r" % url)
    hostport, _, path = url[7:].partition("/")
    host, _, port = hostport.partition(":")
    return host, int(port) if port else 80, "/" + path


def _dechunk(body):
    out = b""
    while body:
        line, _, body = body.partition(b"\r\n")
        n = int(line.split(b";", 1)[0].strip() or b"0", 16)
        if n == 0:
            break
        out += body[:n]
        body = body[n + 2 :]
    return out


def http(method, url, body=b"", headers=None, timeout=5):
    """``(status, body)`` of one HTTP request; raises OSError when nothing answers.

    Args:
        method (str): ``"GET"`` or ``"POST"``.
        url (str): An ``http://`` URL.
        body (bytes): What to send.
        headers (dict): More request headers.
        timeout (float): Seconds to wait for the connection and for each read.
    """
    host, port, path = _split(url)
    head = "%s %s HTTP/1.1\r\nHost: %s:%d\r\nConnection: close\r\nContent-Length: %d\r\n" % (method, path, host, port, len(body))
    for k, v in (headers or {}).items():
        head += "%s: %s\r\n" % (k, v)
    data = head.encode() + b"\r\n" + body
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.settimeout(timeout)
        s.connect(socket.getaddrinfo(host, port)[0][-1])
        while data:
            n = s.send(data)
            data = data[n:]
        reply = b""
        while True:
            chunk = s.recv(2048)
            if not chunk:
                break
            reply += chunk
    finally:
        s.close()
    head, _, rest = reply.partition(b"\r\n\r\n")
    line = head.split(b"\r\n", 1)[0].split()
    if b"transfer-encoding: chunked" in head.lower():
        rest = _dechunk(rest)
    return (int(line[1]) if len(line) > 1 else 0), rest


def _join(base, url):
    """*url* made absolute against *base*, as a description's ``controlURL`` needs."""
    if url.startswith("http://"):
        return url
    host, port, path = _split(base)
    if not url.startswith("/"):
        url = path.rsplit("/", 1)[0] + "/" + url
    return "http://%s:%d%s" % (host, port, url)


def _out_args(xml):
    """The out arguments of a SOAP action's response, as a dict of name and text."""
    out = {}
    i = xml.find("Response")
    if i < 0:
        return out
    i = xml.find(">", i) + 1
    while True:
        a = xml.find("<", i)
        if a < 0 or xml[a + 1] == "/":
            return out
        b = xml.find(">", a)
        inside = xml[a + 1 : b]
        if inside.endswith("/"):
            out[inside[:-1].split()[0]] = ""
            i = b + 1
            continue
        c = xml.find("</", b)
        out[inside.split()[0]] = _unesc(xml[b + 1 : c])
        i = xml.find(">", c) + 1


class Renderer:
    """A DLNA renderer: what it's called, and the means to play on it.

    Args:
        location (str): The URL of its description, from an SSDP answer
            (``found["location"]``).
        description (bytes): The description itself, when you have it
            already; it's fetched otherwise.
        request (callable): ``request(method, url, body, headers)``
            returning ``(status, body)``, to stand in for the network in a
            test. `http` by default.

    Attributes:
        name (str): The name it shows, such as "Living Room TV".
        model (str): Its maker and model.
        udn (str): Its unique id, without the ``uuid:``.
        host (str): Its address.

    Raises:
        OSError: It didn't answer, or its description has no AVTransport,
            so it can't be played on.
    """

    def __init__(self, location, description=None, request=None):
        self.location = location
        self._request = request or http
        if description is None:
            status, description = self._request("GET", location, b"", None)
            if status != 200:
                raise OSError("%s gave HTTP %d for its description" % (location, status))
        xml = description.decode()
        self.host = _split(location)[0]
        self.name = _tag(xml, "friendlyName") or "Renderer at %s" % self.host
        self.model = " ".join(t for t in (_tag(xml, "manufacturer"), _tag(xml, "modelName")) if t)
        udn = _tag(xml, "UDN") or location
        self.udn = udn[5:] if udn.startswith("uuid:") else udn
        base = _tag(xml, "URLBase") or location
        self._control = {}
        i = xml.find("<service>")
        while i >= 0:
            j = xml.find("</service>", i)
            block = xml[i:j]
            st, url = _tag(block, "serviceType"), _tag(block, "controlURL")
            if st and url:
                self._control[st.rsplit(":", 1)[0]] = (st, _join(base, url))
            i = xml.find("<service>", j)
        if self._service(AV_TRANSPORT) is None:
            raise OSError("%s has no AVTransport: it isn't a renderer" % self.name)

    def __repr__(self):
        return "<Renderer %r at %s>" % (self.name, self.host)

    def _service(self, st):
        # Any version of the service: a renderer may offer AVTransport:2.
        return self._control.get(st.rsplit(":", 1)[0])

    def action(self, service, name, args=()):
        """Call one UPnP action and return its out arguments.

        Args:
            service (str): `AV_TRANSPORT` or `RENDERING_CONTROL`.
            name (str): The action, such as ``"GetMediaInfo"``.
            args (tuple): ``(name, value)`` pairs, in the order the action lists them.

        Returns:
            dict: Each out argument's name and text.

        Raises:
            OSError: The renderer has no such service, or refused the action;
                the message holds its UPnP error code and description.
        """
        found = self._service(service)
        if found is None:
            raise OSError("%s has no %s" % (self.name, service.split(":")[-2]))
        st, url = found
        inner = "".join("<%s>%s</%s>" % (k, _esc(str(v)), k) for k, v in args)
        body = (
            '<?xml version="1.0" encoding="utf-8"?>'
            '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" s:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">'
            '<s:Body><u:%s xmlns:u="%s">%s</u:%s></s:Body></s:Envelope>'
        ) % (name, st, inner, name)
        headers = {"Content-Type": 'text/xml; charset="utf-8"', "SOAPAction": '"%s#%s"' % (st, name)}
        status, reply = self._request("POST", url, body.encode(), headers)
        xml = reply.decode()
        if status != 200:
            code = _tag(xml, "errorCode") or "HTTP %d" % status
            why = _tag(xml, "errorDescription") or ""
            raise OSError("%s refused %s: %s %s" % (self.name, name, code, why))
        return _out_args(xml)

    def play(self, url, title="", mime=None):
        """Play *url* now: a video, a song, a picture or an HLS playlist.

        Args:
            url (str): Where the renderer fetches it: an ``http://`` URL it
                can reach, so this device's address and not ``localhost``.
            title (str): The title it shows; the file's name by default.
            mime (str): Its content type, from the extension by default.
        """
        self.action(AV_TRANSPORT, "SetAVTransportURI", (("InstanceID", 0), ("CurrentURI", url), ("CurrentURIMetaData", didl(url, title, mime))))
        self.resume()

    def show(self, display, title="Live screen", wait=10):
        """Play what *display* draws: an `HlsDisplay`, or anything with the ``url`` of an HLS playlist.

        A renderer handed a playlist with no segment in it yet calls it
        invalid and gives up, so this first waits for the stream's first one.

        Args:
            display: What serves the playlist, at its ``url``.
            title (str): What the renderer shows as playing.
            wait (float): Seconds to wait for the first segment.

        Raises:
            OSError: No segment came within *wait* seconds.
        """
        give_up = time.time() + wait
        while True:
            try:
                status, body = self._request("GET", display.url, b"", None)
            except OSError:
                status, body = 0, b""
            if status == 200 and b"#EXTINF" in body:
                break
            if time.time() > give_up:
                raise OSError("%s listed no segment in %g s" % (display.url, wait))
            time.sleep(0.25)
        self.play(display.url, title, HLS)

    def resume(self):
        """Play what's loaded, from where it paused."""
        self.action(AV_TRANSPORT, "Play", (("InstanceID", 0), ("Speed", 1)))

    def pause(self):
        """Pause."""
        self.action(AV_TRANSPORT, "Pause", (("InstanceID", 0),))

    def stop(self):
        """Stop playing."""
        self.action(AV_TRANSPORT, "Stop", (("InstanceID", 0),))

    def state(self):
        """What it's doing: ``"PLAYING"``, ``"PAUSED_PLAYBACK"``, ``"STOPPED"``, ``"TRANSITIONING"`` or ``"NO_MEDIA_PRESENT"``."""
        return self.action(AV_TRANSPORT, "GetTransportInfo", (("InstanceID", 0),)).get("CurrentTransportState", "")

    def playing(self):
        """The URL it has loaded, or ``""``."""
        return self.action(AV_TRANSPORT, "GetMediaInfo", (("InstanceID", 0),)).get("CurrentURI", "")

    def position(self):
        """``(seconds in, seconds long)`` of what it plays; either is 0 when
        it doesn't say, as for a live stream's length."""
        info = self.action(AV_TRANSPORT, "GetPositionInfo", (("InstanceID", 0),))
        return seconds(info.get("RelTime")), seconds(info.get("TrackDuration"))

    def volume(self):
        """Its volume, 0 to 100. Raises OSError on a renderer with no volume of its own."""
        return int(self.action(RENDERING_CONTROL, "GetVolume", (("InstanceID", 0), ("Channel", "Master"))).get("CurrentVolume") or 0)

    def set_volume(self, level):
        """Set its volume, 0 to 100."""
        self.action(RENDERING_CONTROL, "SetVolume", (("InstanceID", 0), ("Channel", "Master"), ("DesiredVolume", max(0, min(100, int(level))))))

    def set_mute(self, on=True):
        """Mute it, or with False, unmute it."""
        self.action(RENDERING_CONTROL, "SetMute", (("InstanceID", 0), ("Channel", "Master"), ("DesiredMute", 1 if on else 0)))


def find(seconds=2.0):
    """The renderers that answer on the network, waiting *seconds* for them.

    It blocks for *seconds*, so run it on a worker in an app. A renderer
    whose description can't be read is left out, with a line saying why.

    Returns:
        list: One `Renderer` for each, in the order they answered.
    """
    out = []
    seen = []
    for found in ssdp.search(st=MEDIA_RENDERER, seconds=seconds):
        location = found.get("location")
        if not location or location in seen:
            continue
        seen.append(location)
        try:
            out.append(Renderer(location))
        except (OSError, ValueError) as exc:
            print("castdisplay.dlna: skipping %s: %s" % (location, exc))
    return out
