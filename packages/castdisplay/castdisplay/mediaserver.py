# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Offer this device's music, videos and photos to a TV, as a DLNA media server.

A TV's media player (Roku Media Player, a Samsung or LG TV's own, VLC's
"Universal Plug'n'Play") lists the DLNA media servers on the network and
plays from them. `MediaServer` is one: you share folders, the TV shows
them under the name you give, and whoever holds the remote picks what plays
and controls it there::

    from castdisplay import mediaserver

    server = mediaserver.MediaServer("Kitchen board")
    server.share_folder("/music", "Music")
    server.share_folder("/videos", "Videos")
    entry = server.advertise()
    ...                                   # server.poll() from a timer
    entry.withdraw()
    server.close()

`advertise` announces the server on the network with SSDP, as every DLNA
server does, and answers players that search for one, so every TV and
player in the house can list it. A TV reads each folder with
ContentDirectory's ``Browse``, and fetches files over plain HTTP, with
``Range`` when it seeks, from the same non-blocking `fileserve.FileServer`
a renderer fetches from. Only files under a shared folder, and files
shared one at a time, are served. Nothing plays until someone picks it on
the TV.

It runs on MicroPython on a board with Wi-Fi, on MicroPython on a computer,
and on CPython.
"""

import os

from . import dlna, fileserve

#: The SSDP search target a media server answers.
MEDIA_SERVER = "urn:schemas-upnp-org:device:MediaServer:1"
#: UPnP's service types for browsing and for what it can serve.
CONTENT_DIRECTORY = "urn:schemas-upnp-org:service:ContentDirectory:1"
CONNECTION_MANAGER = "urn:schemas-upnp-org:service:ConnectionManager:1"
#: Where it serves its description.
DESCRIPTION = "/description.xml"
#: Items a ``Browse`` returns at most, when the TV asks for all of them.
PAGE = 200
#: The kinds of file it lists; anything else in a folder is left out.
KINDS = ("audio/", "video/", "image/")

_CDS = "/cds"
_CMS = "/cms"
_ENVELOPE = (
    '<?xml version="1.0" encoding="utf-8"?>\r\n'
    '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
    's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>%s</s:Body></s:Envelope>\r\n'
)
_DIDL = (
    '<DIDL-Lite xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/" '
    'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:upnp="urn:schemas-upnp-org:metadata-1-0/upnp/">%s</DIDL-Lite>'
)
_PN = {"audio/mpeg": "DLNA.ORG_PN=MP3;", "image/jpeg": "DLNA.ORG_PN=JPEG_LRG;"}
_SINK = "http-get:*:audio/mpeg:*,http-get:*:audio/mp4:*,http-get:*:video/mp4:*,http-get:*:image/jpeg:*,http-get:*:image/png:*"


def _esc(text):
    return dlna._esc(text)


def _kind(mime):
    if mime.startswith("audio/"):
        return "object.item.audioItem.musicTrack"
    if mime.startswith("image/"):
        return "object.item.imageItem.photo"
    return "object.item.videoItem"


def _isdir(path):
    try:
        return os.stat(path)[0] & 0x4000 != 0
    except OSError:
        return False


def _join(folder, name):
    return folder.rstrip("/") + "/" + name


def _name(path):
    return path.rstrip("/").rsplit("/", 1)[-1]


def _title(path):
    name = _name(path)
    return name.rsplit(".", 1)[0] if "." in name[1:] else name


def _listed(name):
    # True for a media file a TV plays: a known extension, and not a playlist.
    mime = dlna._MIME.get(name.rsplit(".", 1)[-1].lower()) if "." in name else None
    return bool(mime) and mime != dlna.HLS and mime.startswith(KINDS)


def _arg(xml, tag):
    got = dlna._tag(xml, tag)
    return "" if got is None else got


def _scpd(actions, variables):
    # A service description: each action is (name, ((arg, direction, variable), ...)).
    out = ['<?xml version="1.0"?>\r\n<scpd xmlns="urn:schemas-upnp-org:service-1-0"><specVersion><major>1</major><minor>0</minor></specVersion><actionList>']
    for name, args in actions:
        out.append("<action><name>%s</name><argumentList>" % name)
        for arg, direction, var in args:
            out.append("<argument><name>%s</name><direction>%s</direction><relatedStateVariable>%s</relatedStateVariable></argument>" % (arg, direction, var))
        out.append("</argumentList></action>")
    out.append("</actionList><serviceStateTable>")
    for var, kind in variables:
        out.append('<stateVariable sendEvents="no"><name>%s</name><dataType>%s</dataType></stateVariable>' % (var, kind))
    out.append("</serviceStateTable></scpd>\r\n")
    return "".join(out).encode()


_CDS_SCPD = _scpd(
    (
        (
            "Browse",
            (
                ("ObjectID", "in", "A_ARG_TYPE_ObjectID"),
                ("BrowseFlag", "in", "A_ARG_TYPE_BrowseFlag"),
                ("Filter", "in", "A_ARG_TYPE_Filter"),
                ("StartingIndex", "in", "A_ARG_TYPE_Index"),
                ("RequestedCount", "in", "A_ARG_TYPE_Count"),
                ("SortCriteria", "in", "A_ARG_TYPE_SortCriteria"),
                ("Result", "out", "A_ARG_TYPE_Result"),
                ("NumberReturned", "out", "A_ARG_TYPE_Count"),
                ("TotalMatches", "out", "A_ARG_TYPE_Count"),
                ("UpdateID", "out", "A_ARG_TYPE_UpdateID"),
            ),
        ),
        ("GetSearchCapabilities", (("SearchCaps", "out", "SearchCapabilities"),)),
        ("GetSortCapabilities", (("SortCaps", "out", "SortCapabilities"),)),
        ("GetSystemUpdateID", (("Id", "out", "SystemUpdateID"),)),
    ),
    (
        ("A_ARG_TYPE_ObjectID", "string"),
        ("A_ARG_TYPE_BrowseFlag", "string"),
        ("A_ARG_TYPE_Filter", "string"),
        ("A_ARG_TYPE_Index", "ui4"),
        ("A_ARG_TYPE_Count", "ui4"),
        ("A_ARG_TYPE_SortCriteria", "string"),
        ("A_ARG_TYPE_Result", "string"),
        ("A_ARG_TYPE_UpdateID", "ui4"),
        ("SearchCapabilities", "string"),
        ("SortCapabilities", "string"),
        ("SystemUpdateID", "ui4"),
    ),
)
_CMS_SCPD = _scpd(
    (
        ("GetProtocolInfo", (("Source", "out", "SourceProtocolInfo"), ("Sink", "out", "SinkProtocolInfo"))),
        ("GetCurrentConnectionIDs", (("ConnectionIDs", "out", "CurrentConnectionIDs"),)),
    ),
    (("SourceProtocolInfo", "string"), ("SinkProtocolInfo", "string"), ("CurrentConnectionIDs", "string")),
)


class MediaServer(fileserve.FileServer):
    """A DLNA media server for the folders and files you share, run from `poll`.

    Args:
        name (str): The name a TV lists it under; default the board's name
            (``boarddev.name()``).
        port (int): The HTTP port; 0 lets the system choose one (on CPython).
        uuid (str): Its UUID; default one made from *name*, the same at
            every start, so a TV keeps its place in the list.
        log (callable): Where to say who asked for what; nowhere by default.

    Attributes:
        name (str): The name a TV lists it under.
        uuid (str): Its UUID.
        browses (int): ``Browse`` requests answered.

    Raises:
        OSError: The port is taken.
    """

    def __init__(self, name=None, port=fileserve.PORT, uuid=None, log=None):
        fileserve.FileServer.__init__(self, port=port, log=log)
        if name is None:
            import boarddev

            name = boarddev.name()
        self.name = name
        self.uuid = uuid or _uuid(name)
        self.browses = 0
        self._folders = []  # (path, title), in the order shared
        self._files = []  # paths shared one at a time
        self._host = None

    # -- what it offers ------------------------------------------------------

    def share_folder(self, path, title=None):
        """List the folder at *path* on the TV, as *title* (default its name),
        with its media files and the folders under it.

        Raises:
            OSError: There's no such folder.
        """
        if not _isdir(path):
            raise OSError("no folder %s" % path)
        path = path.rstrip("/") or "/"
        for kept, _ in self._folders:
            if kept == path:
                return
        self._folders.append((path, title or _name(path)))

    def share_file(self, path, title=None):
        """List one file on the TV, at the top, beside the folders.

        Raises:
            OSError: There's no such file.
        """
        self.share(path)
        if path not in self._files:
            self._files.append(path)

    def unshare_all(self):
        """Offer nothing; a TV still playing a file is cut off."""
        self._folders = []
        self._files = []
        self.unshare()

    def advertise(self):
        """Announce the server, so TVs and players list it, with `omnipython.ssdp.advertise`.

        Returns:
            ssdp.Entry: The entry; ``withdraw`` it before you `close`, and
            TVs drop the server from their lists at once.

        Raises:
            OSError: This port's sockets can't join a multicast group
                (CircuitPython), or UDP port 1900 is taken.
        """
        from omnipython import ssdp

        return ssdp.advertise(self.name, kind=MEDIA_SERVER, port=self.port, path=DESCRIPTION, model="MediaServer", uuid=self.uuid)

    # -- the tree a TV browses ----------------------------------------------

    def _top(self):
        # (id, title, folder path or None, file path or None) for the root's children.
        out = []
        for n, (path, title) in enumerate(self._folders):
            out.append(("%d" % (n + 1), title, path, None))
        for path in self._files:
            out.append(("f" + path, _title(path), None, path))
        return out

    def _path_of(self, oid):
        # The folder or file an object ID names, or None for one outside what's shared.
        if oid.startswith("f") and oid[1:] in self._files:
            return oid[1:]
        n, _, rest = oid.partition("/")
        try:
            base = self._folders[int(n) - 1][0]
        except (ValueError, IndexError):
            return None
        if "/../" in "/" + rest + "/":
            return None
        return _join(base, rest) if rest else base

    def _children(self, oid):
        # (id, title, folder path or None, file path or None) under *oid*, folders first.
        if oid == "0":
            return self._top()
        path = self._path_of(oid)
        if path is None or not _isdir(path):
            return None
        try:
            names = sorted(os.listdir(path))
        except OSError:
            return None
        folders, files = [], []
        for name in names:
            if name.startswith("."):
                continue
            full = _join(path, name)
            child = oid + "/" + name
            if _isdir(full):
                folders.append((child, name, full, None))
            elif _listed(name):
                files.append((child, _title(name), None, full))
        return folders + files

    def _parent(self, oid):
        if oid == "0":
            return "-1"
        if oid.startswith("f") or "/" not in oid:
            return "0"
        return oid.rsplit("/", 1)[0]

    def _didl(self, oid, title, folder, path):
        parent = self._parent(oid)
        if folder is not None or oid == "0":
            kids = self._children(oid)
            return '<container id="%s" parentID="%s" restricted="1" searchable="0" childCount="%d"><dc:title>%s</dc:title><upnp:class>object.container.storageFolder</upnp:class></container>' % (
                _esc(oid),
                _esc(parent),
                len(kids or ()),
                _esc(title),
            )
        mime = dlna.mime_for(path)
        url = self.url(self.share(path), self._host)
        try:
            size = ' size="%d"' % os.stat(path)[6]
        except OSError:
            size = ""
        info = "http-get:*:%s:%sDLNA.ORG_OP=01;DLNA.ORG_CI=0" % (mime, _PN.get(mime, ""))
        return '<item id="%s" parentID="%s" restricted="1"><dc:title>%s</dc:title><upnp:class>%s</upnp:class><res protocolInfo="%s"%s>%s</res></item>' % (
            _esc(oid),
            _esc(parent),
            _esc(title),
            _kind(mime),
            info,
            size,
            _esc(url),
        )

    def browse(self, oid, flag="BrowseDirectChildren", start=0, count=0):
        """What ``Browse`` answers: ``(didl, returned, total)``, or None for an
        object ID that isn't shared. *count* 0 means all of them (`PAGE` at most)."""
        if flag == "BrowseMetadata":
            if oid == "0":
                return _DIDL % self._didl("0", self.name, None, None), 1, 1
            path = self._path_of(oid)
            if path is None:
                return None
            folder = path if _isdir(path) else None
            try:
                os.stat(path)
            except OSError:
                return None
            return _DIDL % self._didl(oid, _title(path) if folder is None else _name(path), folder, None if folder else path), 1, 1
        kids = self._children(oid)
        if kids is None:
            return None
        total = len(kids)
        count = count or PAGE
        page = kids[start : start + min(count, PAGE)]
        return _DIDL % "".join(self._didl(*k) for k in page), len(page), total

    # -- HTTP ---------------------------------------------------------------

    def _read_request(self, c):
        # The FileServer's reader, waiting also for a SOAP request's body.
        c.polls += 1
        try:
            got = c.sock.recv(1024)
        except OSError as e:
            if not fileserve._again(e):
                raise
            got = None
        if got == b"":
            return False
        if got:
            c.inbuf += got
        end = c.inbuf.find(b"\r\n\r\n")
        if end < 0:
            return c.polls < fileserve.REQUEST_POLLS and len(c.inbuf) < fileserve._MAX_HEADER
        head = c.inbuf[:end].decode()
        want = 0
        for line in head.split("\r\n")[1:]:
            k, _, v = line.partition(":")
            if k.strip().lower() == "content-length":
                try:
                    want = int(v.strip())
                except ValueError:
                    want = 0
        if len(c.inbuf) < end + 4 + want:
            return c.polls < fileserve.REQUEST_POLLS and want < 16384
        self.requests += 1
        c.key = ""
        c.body = c.inbuf[end + 4 : end + 4 + want].decode()
        c.out = self._answer(c, head)
        return self._step(c)

    def _answer(self, c, request):
        first = request.split("\r\n", 1)[0].split()
        method = first[0] if first else ""
        path = first[1].split("?", 1)[0] if len(first) > 1 else ""
        if self._host is None:
            self._host = fileserve.own_address()
        if method in ("GET", "HEAD") and path in (DESCRIPTION, _CDS + ".xml", _CMS + ".xml"):
            if self._log:
                self._log("castdisplay.mediaserver: %s %s %s" % (c.addr[0], method, path))
            body = self._description() if path == DESCRIPTION else _CDS_SCPD if path.startswith(_CDS) else _CMS_SCPD
            return self._reply("200 OK", body if method == "GET" else b"", "text/xml; charset=utf-8", len(body))
        if method == "POST" and path in (_CDS + "/control", _CMS + "/control"):
            return self._soap(c, request, path.startswith(_CDS))
        if method in ("SUBSCRIBE", "UNSUBSCRIBE"):
            # It sends no events; a TV that subscribes is told it has.
            return ("HTTP/1.1 200 OK\r\nSID: uuid:%s-events\r\nTIMEOUT: Second-1800\r\nContent-Length: 0\r\nConnection: close\r\n\r\n" % self.uuid).encode()
        return fileserve.FileServer._answer(self, c, request)

    def _reply(self, status, body, mime="text/xml; charset=utf-8", length=None):
        head = "HTTP/1.1 %s\r\nContent-Type: %s\r\nContent-Length: %d\r\nServer: OmniPython UPnP/1.0 DLNADOC/1.50\r\nConnection: close\r\n\r\n" % (
            status,
            mime,
            len(body) if length is None else length,
        )
        return head.encode() + body

    def _soap(self, c, request, cds):
        action = ""
        for line in request.split("\r\n")[1:]:
            k, _, v = line.partition(":")
            if k.strip().lower() == "soapaction":
                action = v.strip().strip('"').rsplit("#", 1)[-1]
        service = CONTENT_DIRECTORY if cds else CONNECTION_MANAGER
        body = getattr(c, "body", "")
        out = None
        if cds and action == "Browse":
            oid = _arg(body, "ObjectID") or "0"
            flag = _arg(body, "BrowseFlag") or "BrowseDirectChildren"
            try:
                start = int(_arg(body, "StartingIndex") or 0)
                count = int(_arg(body, "RequestedCount") or 0)
            except ValueError:
                start, count = 0, 0
            got = self.browse(oid, flag, start, count)
            if self._log:
                self._log("castdisplay.mediaserver: %s Browse %s %s -> %s" % (c.addr[0], oid, flag, "none" if got is None else got[1]))
            if got is not None:
                self.browses += 1
                out = "<Result>%s</Result><NumberReturned>%d</NumberReturned><TotalMatches>%d</TotalMatches><UpdateID>1</UpdateID>" % (_esc(got[0]), got[1], got[2])
            else:
                return self._fault(701, "No such object")
        elif cds and action == "GetSearchCapabilities":
            out = "<SearchCaps></SearchCaps>"
        elif cds and action == "GetSortCapabilities":
            out = "<SortCaps></SortCaps>"
        elif cds and action == "GetSystemUpdateID":
            out = "<Id>1</Id>"
        elif not cds and action == "GetProtocolInfo":
            out = "<Source>%s</Source><Sink></Sink>" % _SINK
        elif not cds and action == "GetCurrentConnectionIDs":
            out = "<ConnectionIDs>0</ConnectionIDs>"
        if out is None:
            if self._log:
                self._log("castdisplay.mediaserver: %s asked for %s, which it doesn't do" % (c.addr[0], action))
            return self._fault(401, "Invalid Action")
        return self._reply("200 OK", (_ENVELOPE % ('<u:%sResponse xmlns:u="%s">%s</u:%sResponse>' % (action, service, out, action))).encode())

    def _fault(self, code, text):
        body = _ENVELOPE % (
            "<s:Fault><faultcode>s:Client</faultcode><faultstring>UPnPError</faultstring><detail>"
            '<UPnPError xmlns="urn:schemas-upnp-org:control-1-0"><errorCode>%d</errorCode><errorDescription>%s</errorDescription></UPnPError>'
            "</detail></s:Fault>" % (code, text)
        )
        return self._reply("500 Internal Server Error", body.encode())

    def _description(self):
        service = "<service><serviceType>%s</serviceType><serviceId>urn:upnp-org:serviceId:%s</serviceId><SCPDURL>%s.xml</SCPDURL><controlURL>%s/control</controlURL><eventSubURL>%s/event</eventSubURL></service>"
        return (
            '<?xml version="1.0"?>\r\n'
            '<root xmlns="urn:schemas-upnp-org:device-1-0" xmlns:dlna="urn:schemas-dlna-org:device-1-0">'
            "<specVersion><major>1</major><minor>0</minor></specVersion>"
            "<device><deviceType>%s</deviceType><friendlyName>%s</friendlyName>"
            "<manufacturer>OmniPython</manufacturer><manufacturerURL>https://omnipython.org/</manufacturerURL>"
            "<modelName>OmniPython media server</modelName><modelNumber>1</modelNumber>"
            "<UDN>uuid:%s</UDN><dlna:X_DLNADOC>DMS-1.50</dlna:X_DLNADOC>"
            "<serviceList>%s%s</serviceList></device></root>\r\n"
            % (
                MEDIA_SERVER,
                _esc(self.name),
                self.uuid,
                service % (CONTENT_DIRECTORY, "ContentDirectory", _CDS, _CDS, _CDS),
                service % (CONNECTION_MANAGER, "ConnectionManager", _CMS, _CMS, _CMS),
            )
        ).encode()


def _uuid(name):
    # A UUID from *name* and this device, the same at every start.
    try:
        from omnipython import ssdp

        return ssdp._uuid_for("mediaserver", name)
    except (ImportError, AttributeError, OSError):
        h = 5381
        for b in ("mediaserver:" + name).encode():
            h = (h * 33 + b) & 0xFFFFFFFF
        x = "%08x" % h
        return "%s-%s-%s-%s-%s%s" % (x, x[:4], x[4:], x[:4], x, x[:4])
