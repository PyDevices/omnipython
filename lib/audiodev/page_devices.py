# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""A browser page's speakers and microphones as endpointkit endpoints.

In MicroPython's WebAssembly port, `audiodev.endpoints.register` lists the
devices the browser reports (``navigator.mediaDevices``) under ``audio.out``
and ``audio.in`` with these providers. Choosing one moves the page's sound
there: every program that plays goes to the chosen speaker, and the
microphone the runtime records from is the chosen one, without opening
anything again::

    import endpointkit
    from audiodev import endpoints

    endpoints.register()
    endpointkit.select("audio.out", "page-out:Headphones")

"System default" is always there and follows the browser's default. An
endpoint's ``caps["page_device"]`` is the browser's deviceId, and it has no
``device`` cap: a program opens its output with no device, as on a board. A
browser names its devices only once the person has let the page use the
microphone; until then they're "Speaker 1", "Microphone 1" and so on. One
that can't send a page's sound to a chosen speaker (no
``AudioContext.setSinkId``) lists the default alone for ``audio.out``.

Until the person allows the microphone, ``audio.in`` has one more endpoint,
"Allow microphone", a device to pair (``web:mic``) in `endpointkit.devices`.
Pairing it, a tap in applibs.app's picker or `endpointkit.pair`, has the
browser ask, then lets the microphone go at once; the labels it then reports
replace "Microphone 1" and the endpoint leaves. If the person says no, it
stays and its ``caps["why"]`` says so. A browser with no ``getUserMedia``
lists no such endpoint.

In MicroPython's page the routing is the runtime's
(``Module.omnipythonBridge.route``), and a runtime from before it lists the
default alone. In Pyodide it's `audiodev.web_audio`'s, which plays and
records there.
"""

import sys

import boarddev
import endpointkit

#: The local id of the endpoint that follows the browser's default device.
DEFAULT = "default"

# The local id of the endpoint that has the browser ask for the microphone.
_ALLOW = "allow"

# Its label, and the id of the device it is.
_ALLOW_LABEL = "Allow microphone"
_ALLOW_DEVICE = "web:mic"

_DEVICES = """(kind) => {
    const media = globalThis.navigator && navigator.mediaDevices;
    const has = !!(media && media.enumerateDevices);
    const can = !!(has && media.getUserMedia);
    let text = '', changes = 0, listed = false, named = false, asking = false, refused = '';
    const refresh = () => media.enumerateDevices().then((found) => {
        const lines = [];
        let labelled = false;
        for (const device of found) {
            // The browser's own aliases for its default: "System default" stands for them.
            if (device.kind !== kind || device.deviceId === 'default' || device.deviceId === 'communications') continue;
            if (device.label) labelled = true;
            lines.push(device.deviceId + '\\t' + (device.label || '').replace(/[\\t\\n]/g, ' '));
        }
        const next = lines.join('\\n');
        if (next !== text || labelled !== named || !listed) { text = next; named = labelled; listed = true; changes++; }
    }, () => {});
    if (has) {
        refresh();
        if (media.addEventListener) media.addEventListener('devicechange', refresh);
    }
    return {
        has: () => has, list: () => text, changes: () => changes, refresh,
        // Whether the page can ask for the microphone and hasn't been given it: one is listed, and its label comes with the grant.
        needs: () => can && listed && !named && text !== '',
        refused: () => refused,
        // The browser's own question; the microphone goes again as soon as it is answered.
        ask: () => {
            if (!can || asking) return;
            asking = true; refused = ''; changes++;
            media.getUserMedia({audio: true}).then((stream) => {
                for (const track of stream.getTracks()) track.stop();
                asking = false; refresh();
                // Every provider lists the names the grant brings, as when a device comes or goes.
                if (media.dispatchEvent) media.dispatchEvent(new Event('devicechange'));
            }, (e) => {
                asking = false; changes++;
                refused = e && e.name === 'NotFoundError' ? 'No microphone found'
                    : e && e.name === 'NotAllowedError' ? 'Blocked: change it in the site settings' : String(e && e.message || e);
            });
        },
    };
}"""

_SINKS = """() => typeof AudioContext !== 'undefined' && 'setSinkId' in AudioContext.prototype"""

_BRIDGE = """() => { const b = globalThis.Module && globalThis.Module.omnipythonBridge; return b && b.route ? b : null; }"""


def _js():
    import js

    return js


def _bridge():
    """What routes the page's sound: the MicroPython page's runtime, or
    `audiodev.web_audio` in Pyodide; None when neither can."""
    if sys.implementation.name != "micropython":
        if sys.platform != "emscripten":
            return None
        from audiodev import web_audio

        return web_audio.router()
    return _js().eval(_BRIDGE)() or None


class PageAudio(endpointkit.Provider):
    """The page's speakers (``capture`` False) or microphones (True).

    Args:
        capture (bool): microphones when True, speakers when False.
        devices (object): what lists the devices, with ``has()``, ``list()``
            (lines of "id<TAB>label") and ``changes()``; the page's own when
            None.
        bridge (object): what routes the page's sound, with ``route(way,
            device_id)`` and ``routeError(way)`` (the last routing's error,
            once, or null); the page's when None.
        sinks (bool): whether a speaker can be chosen; asked of the browser
            when None.
    """

    transport = "web"

    def __init__(self, capture=False, devices=None, bridge=None, sinks=None):
        way = "in" if capture else "out"
        endpointkit.Provider.__init__(self, "audio." + way, "page-" + way)
        self.pairs = bool(capture)  # only the microphone has a grant to pair
        self.way = way
        self.capture = capture
        if devices is None:
            devices = _js().eval(_DEVICES)("audioinput" if capture else "audiooutput")
        if bridge is None:
            bridge = _bridge()
        if sinks is None:
            sinks = capture or bool(_js().eval(_SINKS)())
        self.devices = devices
        self.bridge = bridge
        self.sinks = sinks
        self._ids = {}  # local id -> the browser's deviceId
        self.chosen = []  # local ids, in the order chosen
        self._changes = None
        self._seen = None

    def _why(self):
        """Why only the default is listed, or None when devices can be chosen."""
        if not self.devices.has():
            return "This browser lists no devices"
        if self.bridge is None:
            return "This page's runtime can't route sound"
        if not self.sinks:
            return "This browser plays to its default speaker only"
        return None

    def scan(self):
        self._changes = self.devices.changes()
        # No "device" cap: a program opens its output as before, and the page's
        # sound follows the choice (`apply`), as a board's audio_out does.
        found = [self.endpoint(DEFAULT, "System default", caps={"page_device": ""})]
        ids = {}
        if self._why() is None:
            text = str(self.devices.list())
            n = 0
            for line in text.split("\n") if text else ():
                device_id, label = line.split("\t", 1)
                n += 1
                if not label:
                    label = "%s %d" % ("Microphone" if self.capture else "Speaker", n)
                local = label
                k = 2
                while local in ids:  # two of the same device
                    local = "%s #%d" % (label, k)
                    k += 1
                ids[local] = device_id
                found.append(self.endpoint(local, local, caps={"page_device": device_id}))
        else:
            found[0].caps["why"] = self._why()
        if self.capture and self.devices.needs():
            why = str(self.devices.refused()) or "Tap to have the browser ask"
            found.append(self.endpoint(_ALLOW, _ALLOW_LABEL, endpointkit.NEEDS_PAIRING,
                                       caps={"why": why, "grant": True}, device=_ALLOW_DEVICE))
        self._ids = ids
        self._seen = [(ep.id, ep.state, ep.caps.get("why")) for ep in found]
        return found

    def poll(self):
        if self.devices.changes() == self._changes:
            error = self.bridge.routeError(self.way) if self.bridge is not None else None
            if error:
                boarddev.log("audiodev.page_devices", str(error))
            return None
        before = self._seen
        found = self.scan()
        return found if self._seen != before else None

    def pair(self, endpoint, secret=None):
        """Have the browser ask for the microphone; what it reports next follows from `poll`."""
        if endpoint.local_id != _ALLOW:
            endpointkit.Provider.pair(self, endpoint, secret)
        self.devices.ask()

    def apply(self, endpoint, chosen):
        local = endpoint.local_id
        if chosen and local == _ALLOW:
            raise OSError(endpoint.caps.get("why") or "Tap to have the browser ask")
        if chosen and local != DEFAULT and local not in self._ids:
            raise OSError(self._why() or "%s isn't listed now" % endpoint.label)
        if chosen and local not in self.chosen:
            self.chosen.append(local)
        elif not chosen and local in self.chosen:
            self.chosen.remove(local)
        endpoint.state = endpointkit.CONNECTED if chosen else endpointkit.AVAILABLE
        if self.bridge is not None:
            # A page has one speaker and one microphone at a time: the first chosen.
            first = self.chosen[0] if self.chosen else DEFAULT
            self.bridge.route(self.way, self._ids.get(first, ""))
