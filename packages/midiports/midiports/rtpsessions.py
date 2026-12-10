# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Network MIDI sessions on the local network, as endpoints to join.

`midiports.endpoints.register` lists one more endpoint under ``midi.in``
and ``midi.out`` wherever there's a network and mDNS: "Find network MIDI
sessions". Tapping it in applibs.app's picker (or `endpointkit.pair`) looks for
RTP-MIDI sessions for `LOOK_MS`: a Mac's network session, rtpMIDI on a
Windows PC, another board's own session. Each one that answers is listed
by its name under both kinds, to choose like any other port, and the
endpoint stays to look again.

Choosing a session joins it as the initiator
(`midiports.rtpmidi.connect_ports`), and the session sees this device by
its name. Choosing it under both kinds joins it once; letting it go under
both leaves. A session that drops is joined again by itself. This device's
own session, the one others join ("Network (RTP-MIDI)" on a board), is
never listed here.

A session chosen before a restart is joined again by its name: the link
looks for it on the network until it answers, so nobody has to tap Find.

This is the endpoints' backend, as `midiports.webble` is for Bluetooth:
``available()``, ``open_port(info)``, ``state()``, ``why()``,
``request()``, ``changes()``, ``recall(name)`` and ``service()``.
"""

from . import IN, OUT, PortInfo, rtpmidi
from .onboard import _In, _Out

#: What the endpoint that looks for sessions says.
ASK = "Find network MIDI sessions"
#: Keep that endpoint listed beside the sessions, to look again.
KEEP_ASKING = True
#: What it says under its name, by `state`.
ASKING = {
    "idle": "Tap to look on the network",
    "none": "None answered: tap to look again",
}
#: How long, in milliseconds, a tap looks for sessions. Answers come back
#: as multicast, which a board on Wi-Fi often misses: an ESP32-P4 heard a
#: session in two looks of three at 1.5 s and in every one at 3 s.
LOOK_MS = 3000
#: How often, in milliseconds, a session recalled by name is looked for
#: until it answers. Each look holds the program for a moment.
RECALL_LOOK_MS = 10000

_found = {}  # session name -> (ip, port), or None for one recalled by name
_open = {}  # session name -> _Session
_changes = [0]
_state = ["idle"]


def possible():
    """Whether this device can look for sessions: UDP sockets and an ``mdns`` module."""
    if not rtpmidi.available():
        return False
    try:
        import mdns  # noqa: F401
    except ImportError:
        return False
    return True


def _own_names():
    names = [rtpmidi._default_name()]
    server = rtpmidi._shared_mdns
    if server is not None:
        try:
            names.append(server.instance_name)
        except Exception:  # noqa: BLE001 - a server that's going away
            pass
    return names


class _Session:
    """One session joined, shared by its input and its output."""

    def __init__(self, name, where):
        self.name = name
        self.where = where
        self.link = None
        self.users = 0

    def open(self):
        if self.link is None:
            if self.where is None:
                self.link = rtpmidi.connect_ports(self.name, discover_interval_ms=RECALL_LOOK_MS)
            else:
                ip, port = self.where
                self.link = rtpmidi.connect_ports(self.name, host=ip, port=port)
        self.users += 1

    def let_go(self):
        self.users -= 1
        if self.users > 0:
            return
        link, self.link = self.link, None
        self.users = 0
        if _open.get(self.name) is self:
            del _open[self.name]
        if link is not None:
            link[0].close()


def state():
    """``"idle"``, or ``"none"`` after a look that found nothing."""
    return _state[0]


def why():
    """Nothing: what a look found is in the list, and `ASKING` says the rest."""
    return None


def request(look=None):
    """Look for sessions for `LOOK_MS` and list each one that answers.

    Args:
        look (callable): finds them, given a timeout in milliseconds, as
            ``(name, ip, port)`` tuples; `midiports.rtpmidi.discover` when None.
    """
    look = look or rtpmidi.discover
    own = _own_names()
    seen = 0
    for name, ip, port in look(LOOK_MS):
        if name in own:
            continue
        _found[name] = (ip, port)
        seen += 1
    _state[0] = "idle" if seen or _found else "none"
    _changes[0] += 1


def changes():
    """A count that moves whenever the sessions listed do."""
    return _changes[0]


def recall(name):
    """List *name*, chosen before a restart, to join by its name. Returns True."""
    if name not in _found:
        _found[name] = None
        _changes[0] += 1
    return True


def available():
    """``PortInfo`` for each session found or joined, both ways round."""
    out = []
    names = list(_found)
    for name in _open:
        if name not in names:
            names.append(name)
    for name in names:
        out.append(PortInfo(name, name, IN))
        out.append(PortInfo(name, name, OUT))
    return tuple(out)


def open_port(info):
    """Join the session (once for both directions) and return one direction of it."""
    session = _open.get(info.id)
    if session is None:
        session = _Session(info.id, _found.get(info.id))
    session.open()
    _open[info.id] = session
    return _In(session) if info.direction == IN else _Out(session)


def service():
    """Keep each joined session answering while nothing reads it."""
    for session in list(_open.values()):
        if session.link is None:
            continue
        try:
            session.link[0].any()
        except Exception:  # noqa: BLE001 - the link keeps it and raises it to its reader
            pass


def forget():
    """Leave every session and forget what was found, as a restart would."""
    for session in list(_open.values()):
        session.users = 1
        session.let_go()
    _open.clear()
    _found.clear()
    _state[0] = "idle"
    _changes[0] += 1
