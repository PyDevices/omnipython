# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""A computer's, a browser page's or a board's MIDI ports as endpointkit endpoints, chosen once for every program.

Register the providers, choose ports in a picker or a script, and read every
chosen input as one port and write every chosen output at once::

    import adafruit_midi
    import endpointkit
    from midiports import endpoints

    endpoints.register()
    endpointkit.select("midi.in", [ep.id for ep in endpointkit.endpoints("midi.in")])
    midi = adafruit_midi.MIDI(midi_in=endpoints.merged_in(), midi_out=endpoints.fan_out())

Windows' ports come from `midiports.windows`, Linux raw MIDI from
`midiports.linux`, an Android phone's from its MidiManager through
`midiports.android`, and a browser page's from Web MIDI through
`midiports.webmidi`. An endpoint's id holds the port's name, which stays put
across reboots where Windows' indices don't, so a saved choice finds its port
again. Choosing a port opens it, and letting it go closes it: on Windows a
port is held by one program at a time, so read it through `merged_in` rather
than opening it again.

Ports plugged in later are found by `endpointkit.poll`, which rescans every
``rescan_ms``.

On a board, the endpoints are the board's own MIDI links (`midiports.onboard`):
the board as a USB-MIDI device to a computer, BLE-MIDI that a computer or a
phone connects to, a MIDI socket on a UART where the board's config names
one, and RTP-MIDI over the network (`"Network (RTP-MIDI)"`) where the board
has networking. Bluetooth MIDI controllers near the board are listed too, by
name, once a picker has looked for them (`midiports.blenearby`).

A board or a computer with a network and mDNS also lists "Find network
MIDI sessions" in each direction (`midiports.rtpsessions`): tapping it
looks for RTP-MIDI sessions on the network, a Mac's, rtpMIDI's on Windows
or another board's, and each one found is listed by its name, to join by
choosing it.

A browser offers no ports until the person allows MIDI for the page. Until
then each direction lists one endpoint, "Allow MIDI", that needs pairing:
pairing it (a tap in applibs.app's picker, or `endpointkit.pair`) has the browser
ask. In a page that endpoint is a device too (``midi:webmidi:allow``), so
`endpointkit.devices` lists it as a device that needs pairing. A page the person allowed before lists its ports at once.
Where the browser has no Web MIDI, or the person said no, that endpoint is
unavailable and its ``caps["why"]`` says why.

In a browser the other tabs of the same page are ports too, through
`midiports.tabs`: "Tab: Synth Station" is an output that plays the Synth
Station running in another tab, and an input hearing what it sends.
`merged_in` and `fan_out` cover the page's ports and the tabs alike.

A browser with Web Bluetooth also lists "Choose a Bluetooth MIDI device" in
each direction (`midiports.webble`): pairing it opens the browser's chooser,
and the device picked is listed by its name, both ways round.
"""

import sys
import time

import endpointkit

from . import IN, OUT, PortIn, PortOut

#: How often, in milliseconds, `endpointkit.poll` looks for new ports.
RESCAN_MS = 2000

#: The local id of the endpoint that stands for a browser's permission.
ALLOW = "allow"

#: The local id of the endpoint that says how to add a synth, when a page has none.
NONE = "none"

#: What that endpoint says, by the page's state (`midiports.webmidi.state`).
_ASKING = {
    "idle": "Tap to have the browser ask",
    "asking": "The browser is asking",
}

_ticks_ms = getattr(time, "ticks_ms", None)
_ticks_diff = getattr(time, "ticks_diff", None)
if _ticks_ms is None:

    def _ticks_ms():
        return int(time.monotonic() * 1000)

    def _ticks_diff(a, b):
        return a - b


def _backend():
    """The module that lists and opens this host's ports, or None."""
    if sys.platform in ("webassembly", "emscripten"):
        from . import webmidi

        return webmidi
    if sys.platform == "win32":
        from . import windows

        return windows
    if sys.platform == "linux":
        from . import linux

        return linux
    if sys.platform == "android":
        from . import android

        return android
    return None


class HostMidi(endpointkit.Provider):
    """One direction of the host's MIDI ports.

    Args:
        direction (str): `midiports.IN` or `midiports.OUT`.
        backend (module): what lists and opens the ports, with ``available()``
            and ``open_port(info)``; the host's own when None. One whose ports
            need the person's permission first (a browser's) has ``state()``,
            ``why()``, ``request()`` and ``changes()`` too, as
            `midiports.webmidi` does. Its ``ASK`` names the endpoint
            that asks (``"Allow MIDI"`` when it has none), and a true
            ``KEEP_ASKING`` keeps that endpoint beside the ports, as
            `midiports.webble`'s, which adds a device each time, and
            ``ASKING`` says what it reads under its name, by state, in
            place of a browser's words. ``recall(local_id)``, where there
            is one, lists a port chosen before a restart that a scan
            hasn't found, returning True if it can. A true
            ``LOCAL_IDS`` makes each port's ``id`` its endpoint's local id
            in place of its name, ``CAPS`` gives the endpoints their
            capabilities, a false ``REMEMBER`` keeps a choice from being
            saved, and ``service()``, where there is one, runs on every
            `poll` (`midiports.onboard`'s links have all four).
            ``linked(info)``, where there is one, says whether an open
            port's device is reached yet: until it is, the port is chosen
            but not connected, as while `midiports.blenearby` finds and
            connects to a controller. ``NAMES``,
            a dict from direction to a provider name, names the provider
            in place of ``<module>-midi-<direction>``, so its endpoints'
            ids read ``synth:board``.
        rescan_ms (int): how often `poll` lists the ports again.
    """

    def __init__(self, direction, backend=None, rescan_ms=RESCAN_MS):
        self.backend = backend or _backend()
        if self.backend is None:
            raise OSError("no MIDI ports on %s" % sys.platform)
        names = getattr(self.backend, "NAMES", {})
        backend_name = getattr(self.backend, "__name__", None)
        where = backend_name.rsplit(".", 1)[-1] if backend_name else names.get(IN) or names.get(OUT)
        name = names.get(direction)
        if name is None:
            name = "%s-midi-%s" % (where, direction)
        endpointkit.Provider.__init__(self, "midi.in" if direction == IN else "midi.out", name)
        self.direction = direction
        self._device_prefix = "midi:" + where + ":"
        self._fixed_device = getattr(self.backend, "_fixed_device", None)
        self.transport = self._fixed_device.split(":", 1)[0] if self._fixed_device else "midi"
        # In a page, a permission to ask for is a device to pair, listed under "Pair new device".
        self.pairs = getattr(self.backend, "state", None) is not None and sys.platform in ("webassembly", "emscripten")
        # Nearby BLE-MIDI and RTP sessions list peers before a link is open.
        self._auto_discovery_only = getattr(self.backend, "recall", None) is not None
        self.role = endpointkit.OFFER if getattr(self.backend, "_offers_midi", False) else endpointkit.USE
        #: Whether a store keeps this provider's choices across a restart.
        self.remember = getattr(self.backend, "REMEMBER", True)
        self.rescan_ms = rescan_ms
        self.open = {}  # local id -> open port
        self._infos = {}  # local id -> PortInfo
        self._last = _ticks_ms()
        self._seen = None
        self._changes = None

    def _allow(self):
        """The endpoint standing for a permission not given yet, or None once it's given."""
        state = getattr(self.backend, "state", None)
        if state is None:
            return None
        state = state()
        if state == "granted":
            return None
        label = getattr(self.backend, "ASK", "Allow MIDI")
        asking = getattr(self.backend, "ASKING", _ASKING).get(state)
        if asking is not None:
            device = self._device_prefix + ALLOW if self.pairs else None
            return self.endpoint(ALLOW, label, endpointkit.NEEDS_PAIRING, caps={"why": asking, "grant": True}, device=device)
        why = self.backend.why() or "No MIDI here"
        return self.endpoint(ALLOW, label, endpointkit.UNAVAILABLE, caps={"why": why})

    def scan(self):
        self._last = _ticks_ms()
        changes = getattr(self.backend, "changes", None)
        self._changes = changes() if changes is not None else None
        allow = self._allow()
        keep = getattr(self.backend, "KEEP_ASKING", False)
        if allow is not None and not keep:
            self._infos = {}
            self._seen = [allow.id, allow.state, allow.caps["why"]]
            return [allow]
        infos = {}
        found = [allow] if allow is not None else []
        by_id = getattr(self.backend, "LOCAL_IDS", False)
        caps = getattr(self.backend, "CAPS", None)
        is_synth = getattr(self.backend, "synth_name", None) if self.direction == OUT else None
        synths = []
        ports = []
        available = self.backend.available()
        counts = {}
        by_name = getattr(self.backend, "_directional_ids", False)
        if by_name:
            for info in available:
                key = (info.name, info.direction)
                counts[key] = counts.get(key, 0) + 1
        port_key = getattr(self.backend, "_device_port", None)
        for info in available:
            if info.direction != self.direction:
                continue
            local = str(info.id) if by_id else info.name
            n = 2
            while local in infos:  # two of the same device
                local = "%s #%d" % (info.name, n)
                n += 1
            infos[local] = info
            state = self._state(local, info)
            label = info.name if by_id else local
            port_caps = dict(caps) if caps else {}
            device = self._fixed_device
            if device == "usb:local":
                port_caps["device_name"] = "USB port"
            if device is None:
                key = str(info.id) if port_key is None else port_key(info)
                if by_name:
                    # Some hosts assign unrelated IDs to the two directions.
                    same_name = info.name and all(counts.get((info.name, way), 0) <= 1 for way in (IN, OUT))
                    key = "name:" + info.name if same_name else "id:" + key
                device = self._device_prefix + key
            if is_synth is not None and is_synth(info.name):
                # The computer's own synth is this page's "Board synth", listed first.
                port_caps["synth"] = True
                label = "Board synth (%s)" % info.name
                synths.append(self.endpoint(local, label, state, caps=port_caps, device=device))
            else:
                ports.append(self.endpoint(local, label, state, caps=port_caps or None, device=device))
        found.extend(synths)
        found.extend(ports)
        help_for_none = getattr(self.backend, "no_output", None)
        silent = getattr(self.backend, "silent_name", None)
        sounds = [ep for ep in ports if silent is None or not silent(ep.label)]
        if self.direction == OUT and help_for_none is not None and not synths and not sounds and allow is None:
            found.append(self.endpoint(NONE, "No MIDI output", endpointkit.UNAVAILABLE, caps={"why": help_for_none()}))
        self._infos = infos
        self._seen = [(ep.id, ep.label, ep.state, ep.device) for ep in found] + ([allow.caps["why"]] if allow is not None else [])
        return found

    def _state(self, local, info):
        """`endpointkit.CONNECTED` for an open port whose device is reached, else `endpointkit.AVAILABLE`."""
        if local not in self.open:
            return endpointkit.AVAILABLE
        linked = getattr(self.backend, "linked", None)
        if linked is not None and info is not None and not linked(info):
            return endpointkit.AVAILABLE
        return endpointkit.CONNECTED

    def poll(self):
        service = getattr(self.backend, "service", None)
        if service is not None:
            service()
        changes = getattr(self.backend, "changes", None)
        moved = changes is not None and changes() != self._changes
        if not moved and _ticks_diff(_ticks_ms(), self._last) < self.rescan_ms:
            return None
        before = self._seen
        found = self.scan()
        return found if self._seen != before else None

    def look(self):
        """The picker shows this list: a backend that looks for devices (``look()``) looks now."""
        look = getattr(self.backend, "look", None)
        if look is not None:
            look()

    def pair(self, endpoint, secret=None):
        """Have the browser ask the person for MIDI; the ports follow from `poll`."""
        request = getattr(self.backend, "request", None)
        if endpoint.local_id != ALLOW or request is None:
            endpointkit.Provider.pair(self, endpoint, secret)
        request()

    def recall(self, local_id):
        """The endpoint of a port chosen before a restart, where the backend
        can list it before it's found (`midiports.rtpsessions` joins a
        session by its name, `midiports.blenearby` connects to a device by
        its name); None otherwise."""
        recall = getattr(self.backend, "recall", None)
        if recall is None or not recall(local_id):
            return None
        for ep in self.scan():
            if ep.local_id == local_id:
                return ep
        return None

    def apply(self, endpoint, chosen):
        local = endpoint.local_id
        if local not in self._infos and local not in self.open:
            if chosen and local == ALLOW and getattr(self.backend, "KEEP_ASKING", False):
                raise OSError("tap it to choose a device")
            if chosen:
                raise OSError(endpoint.caps.get("why") or "%s isn't a port" % endpoint.label)
            return
        if chosen:
            if local not in self.open:
                self.open[local] = self.backend.open_port(self._infos[local])
            endpoint.state = self._state(local, self._infos.get(local))
        else:
            port = self.open.pop(local, None)
            endpoint.state = endpointkit.AVAILABLE
            if port is not None:
                port.close()

    def keeps(self, local_id):
        keeps = getattr(self.backend, "keeps", None)
        return self.remember if keeps is None else keeps()

    def settled(self):
        error = getattr(self.backend, "settlement_error", None)
        if error is not None:
            message = error()
            if message and self.open:
                self.stop()
                raise OSError(message)

    def stop(self):
        for port in self.open.values():
            port.close()
        self.open.clear()


def _providers_of(providers):
    return list(providers) if isinstance(providers, (list, tuple)) else [providers]


class Merged(PortIn):
    """Every chosen input as one port, of one provider or a list of them.

    It reads one port until it has nothing waiting, then the next, so a
    message is never cut by another port's bytes. ``take_timestamp`` hands
    out the stamps of the port it last read from.
    """

    def __init__(self, providers):
        PortIn.__init__(self)
        self.providers = _providers_of(providers)
        self.provider = self.providers[0] if self.providers else None
        self._order = []
        self._at = 0
        self._last = None

    def _ports(self):
        ports = [port for provider in self.providers for port in provider.open.values()]
        if ports != self._order:
            self._order = ports
            self._at = 0
        return ports

    def any(self):
        return sum(p.any() for p in self._ports() if hasattr(p, "any"))

    def readinto(self, buf, nbytes=None):
        ports = self._ports()
        for _ in range(len(ports)):
            port = ports[self._at % len(ports)]
            got = port.readinto(buf, nbytes)
            if got:
                self._last = port
                return got
            self._at += 1
        return None

    def read(self, nbytes=None):
        """The next waiting bytes from one chosen input, as ``bytes``, or
        ``None``. Each port's own ``read`` does the reading, so a SysEx comes
        out whole where that port hands one out whole."""
        ports = self._ports()
        for _ in range(len(ports)):
            port = ports[self._at % len(ports)]
            got = port.read(nbytes)
            if got:
                self._last = port
                return got
            self._at += 1
        return None

    def take_timestamp(self):
        return self._last.take_timestamp() if self._last is not None else None


class FanOut(PortOut):
    """Every chosen output at once, of one provider or a list of them: what
    you write goes to each."""

    def __init__(self, providers):
        self.providers = _providers_of(providers)
        self.provider = self.providers[0] if self.providers else None

    def write(self, buf, nbytes=None):
        n = len(buf) if nbytes is None else nbytes
        for port in [port for provider in self.providers for port in provider.open.values()]:
            port.write(buf, n)
        return n


_providers = {}
_also = {IN: [], OUT: []}
# In-process backends (`add_backend`): direction -> providers, and backend -> its providers.
_added = {IN: [], OUT: []}
_backends = []


def _sessions(registry, sessions):
    if sessions is not None:
        _also[IN].append(registry.register(HostMidi(IN, sessions)))
        _also[OUT].append(registry.register(HostMidi(OUT, sessions)))


def register(registry=None, backend=None):
    """Register the host's MIDI inputs and outputs; returns ``(inputs, outputs)``.

    In a browser, with no *backend* given, the other tabs' inputs and outputs
    are registered too (`midiports.tabs`), and Bluetooth MIDI devices the
    person chooses (`midiports.webble`); `merged_in` and `fan_out` cover
    them. On a board it's each of the board's MIDI links
    (`midiports.onboard`), and ``(inputs, outputs)`` are the first link's.
    On a board or a computer with a network and mDNS, with no *backend*
    given, network MIDI sessions to join are listed too
    (`midiports.rtpsessions`).
    A board with no link, where `add_backend` has added an in-process
    backend or there are sessions to join, registers nothing more and
    returns ``(None, None)``.
    Registering again returns the providers already registered.

    Raises:
        OSError: there's no MIDI here: a system without MIDI ports, or a
            board with no link `midiports.onboard` can open, and no
            in-process backend.
    """
    if not _providers:
        registry = registry or endpointkit.registry
        # A choice can notify readers during registration. Publish the complete
        # provider list before they reopen their MIDI ports.
        with registry.batch():
            _also[IN], _also[OUT] = [], []
            links = []
            sessions = None
            if backend is None and sys.platform not in ("webassembly", "emscripten"):
                from . import rtpsessions

                if rtpsessions.possible():
                    sessions = rtpsessions
            if backend is None and _backend() is None:
                from . import onboard

                if sys.platform not in onboard.HOSTS:
                    links = onboard.links(registry)
                    if not links:
                        if not _backends and sessions is None:
                            raise OSError("no MIDI on this board: no USB device, Bluetooth LE or midi_uart role")
                        _providers[IN] = _providers[OUT] = None
                        _sessions(registry, sessions)
                        return None, None
                    backend = links.pop(0)
            _providers[IN] = registry.register(HostMidi(IN, backend))
            _providers[OUT] = registry.register(HostMidi(OUT, backend))
            for link in links:
                _also[IN].append(registry.register(HostMidi(IN, link)))
                _also[OUT].append(registry.register(HostMidi(OUT, link)))
            _sessions(registry, sessions)
            if backend is None and sys.platform in ("webassembly", "emscripten"):
                from . import tabs

                _also[IN].append(registry.register(HostMidi(IN, tabs)))
                _also[OUT].append(registry.register(HostMidi(OUT, tabs)))

                from . import webble

                _also[IN].append(registry.register(HostMidi(IN, webble)))
                _also[OUT].append(registry.register(HostMidi(OUT, webble)))
    return _providers[IN], _providers[OUT]


def add_backend(backend, registry=None):
    """List an in-process backend's ports beside the host's, before or after `register`.

    A backend here is anything `HostMidi` takes that runs in this program, a
    synth say, rather than reaching a device. ``DIRECTIONS`` names the
    directions it has (both when it has none), and ``NAMES`` its providers'
    names, so a synth's output can read ``synth:board``. `merged_in` and
    `fan_out` reach its ports, and `register` on a board with no MIDI link
    no longer raises once one is added. Adding the same backend again
    returns the providers it already has.

    Args:
        backend (module or object): what lists and opens the ports.
        registry (endpointkit.Registry or None): endpointkit's own when None.

    Returns:
        ``(input, output)``: its providers, None for a direction it hasn't.
    """
    for known, found in _backends:
        if known is backend:
            return found
    registry = registry or endpointkit.registry
    found = {IN: None, OUT: None}
    # An automatic choice can reopen merged_in as soon as it is notified.
    with registry.batch():
        for direction in getattr(backend, "DIRECTIONS", (IN, OUT)):
            provider = registry.register(HostMidi(direction, backend))
            _added[direction].append(provider)
            found[direction] = provider
        found = (found[IN], found[OUT])
        _backends.append((backend, found))
    return found


def remove_backend(backend, registry=None):
    """Take an in-process backend `add_backend` added off the lists, closing its open ports."""
    registry = registry or endpointkit.registry
    for i, (known, found) in enumerate(_backends):
        if known is backend:
            del _backends[i]
            for direction, provider in zip((IN, OUT), found):
                if provider is not None:
                    _added[direction].remove(provider)
                    registry.unregister(provider)
            return


def _every(direction, also):
    return [p for p in [_providers.get(direction)] + also[direction] + _added[direction] if p is not None]


def merged_in():
    """One port reading every chosen MIDI input. `register` or `add_backend` first."""
    return Merged(_every(IN, _also))


def fan_out():
    """One port writing to every chosen MIDI output. `register` or `add_backend` first."""
    return FanOut(_every(OUT, _also))
