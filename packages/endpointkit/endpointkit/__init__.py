# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Choose where audio goes, which MIDI ports are in, which network carries traffic.

endpointkit keeps one list of everything a device can connect to, by kind,
and one choice per kind for the whole device. A script lists and picks::

    import endpointkit

    for ep in endpointkit.endpoints("audio.out"):
        print(ep.id, ep.label, ep.state)
    endpointkit.select("audio.out", "a2dp:speaker")

and a program that plays, casts or connects hears when the choice moves::

    def moved(event, kind):
        if event == endpointkit.SELECTION:
            reopen(endpointkit.selected(kind))

    endpointkit.subscribe("audio.out", moved)

The five ideas
--------------
A **kind** names a role: ``audio.out``, ``audio.in``, ``midi.in``,
``midi.out``, ``net``, ``cast.target``, ``camera``, ``gamepad``, ``keys``,
``pointer``, ``assistant``. Each says whether one endpoint is chosen at a time (a camera, a
cast target, the default network) or many (MIDI inputs merge, audio can fan
out), and what a person calls it, with an icon, for a picker or a status bar
to show (`title`, `icon`), and where a person finds it (`group`): one of
Connections' groups (`GROUPS`: sound, MIDI, screens, links), or `SETTINGS`
for what the device keeps set up, such as its network and the keyboards
paired with it. `add_kind` adds another without changing anything here.

A **provider** is one transport for one kind: I2S, USB audio or Bluetooth
for ``audio.out``. The library that owns the transport registers it, so this
package knows no transport by name. A provider says which shared
**resources** it takes (a radio, the USB port, an I2S bus): two choices that
take the same resource can't both stand, and `select` says what a choice
would stop before it stops it.

An **endpoint** is what a provider finds: a stable ``id``, a ``label`` a
person recognises, a ``state`` and what it can do (``caps``). Finding can be
slow (a Bluetooth scan, cast discovery), so providers report in `poll`, and
the list fills as it goes.

A **selection** is the chosen endpoints of a kind, for the whole device. It
is saved when a store is set (`set_store`) and comes back after a restart. A
chosen endpoint that isn't there yet stays chosen and is used when it shows
up. A program may **pin** a kind for itself while it runs; the pin wins over
the device's choice until it's lifted.

A **subscription** calls you when a kind's endpoints, their states or its
selection change.

Nothing here runs on its own: call `poll` from a timer (applibs.app's Shell does)
so slow providers can report. Nothing here draws either: the picker is
applibs.app's, and a script uses these calls directly.
"""

import boarddev

try:
    import json
except ImportError:  # a CircuitPython build without json
    json = None

try:
    import os
except ImportError:
    os = None

#: One endpoint of the kind is chosen at a time.
ONE = 1
#: Any number of endpoints of the kind are chosen at once.
MANY = 0

#: The kinds every device knows, and how many of each can be chosen.
KINDS = {
    "audio.out": MANY,
    "audio.in": ONE,
    "midi.in": MANY,
    "midi.out": MANY,
    "net": ONE,
    "cast.target": ONE,
    "camera": ONE,
    "gamepad": MANY,
    "keys": MANY,
    "pointer": MANY,
    "assistant": ONE,
}

#: What a person calls each kind, and its icon: a Material Symbols name, which
#: the ``icons`` package draws. `add_kind` adds to it.
NAMES = {
    "audio.out": ("Audio out", "volume_up"),
    "audio.in": ("Audio in", "mic"),
    "midi.in": ("MIDI in", "piano"),
    "midi.out": ("MIDI out", "music_note"),
    "net": ("Network", "wifi"),
    "cast.target": ("Cast to", "cast"),
    "camera": ("Camera", "photo_camera"),
    "gamepad": ("Gamepads", "sports_esports"),
    "keys": ("Keyboards", "keyboard"),
    "pointer": ("Pointers", "mouse"),
    "assistant": ("Assistant", "smart_toy"),
}
#: The icon of a kind added with none.
OTHER_ICON = "cable"

#: Connections' groups, in the order a picker lists them: where sound, MIDI
#: and pictures go, and the links to other devices.
GROUPS = ("Sound", "MIDI", "Screens", "Links")
#: The group of a kind a person sets up once and leaves, in Settings rather
#: than Connections: the network, paired keyboards, storage, the assistant.
SETTINGS = "Settings"
#: The group of a kind added with none.
OTHER_GROUP = "Links"

#: Where a person finds each kind: one of `GROUPS`, or `SETTINGS`. It names
#: the kinds OmniPython's own libraries add too (a phone's media, serial
#: ports, storage, the board as a keyboard to a computer), so each has its
#: place whichever loads first. `add_kind` adds to it.
GROUP = {
    "audio.out": "Sound",
    "audio.in": "Sound",
    "media": "Sound",
    "midi.in": "MIDI",
    "midi.out": "MIDI",
    "osc": "MIDI",
    "net": SETTINGS,
    "cast.target": "Screens",
    "camera": "Screens",
    "gamepad": SETTINGS,
    "keys": SETTINGS,
    "pointer": SETTINGS,
    "assistant": SETTINGS,
    "storage": SETTINGS,
    "serial": "Links",
    "lora.radio": "Links",
    "espnow.peer": "Links",
    "thread.net": "Links",
    "zigbee.net": "Links",
    "keys.out": SETTINGS,
    "pointer.out": SETTINGS,
    "gamepad.out": SETTINGS,
    "storage.out": SETTINGS,
    "net.out": SETTINGS,
    "camera.out": SETTINGS,
    "soundcard.out": SETTINGS,
}

#: Device service roles. A provider uses a service on a peer or offers one to it.
USE = "use"
OFFER = "offer"

#: For each service name, the endpoint kinds for each role.
SERVICES = {
    "Audio": {USE: ("audio.out", "audio.in"), OFFER: ("audio.in", "soundcard.out")},
    "Now Playing": {USE: ("media",), OFFER: ()},
    "Keyboard": {USE: ("keys",), OFFER: ("keys.out",)},
    "Mouse": {USE: ("pointer",), OFFER: ("pointer.out",)},
    "Storage": {USE: ("storage",), OFFER: ("storage.out",)},
    "Gamepad": {USE: ("gamepad",), OFFER: ("gamepad.out",)},
    "MIDI": {USE: ("midi.in", "midi.out"), OFFER: ("midi.in", "midi.out")},
    "Network": {USE: ("net",), OFFER: ("net.out",)},
    "Camera": {USE: ("camera",), OFFER: ("camera.out",)},
    "Screen": {USE: ("cast.target",), OFFER: ()},
    "Serial": {USE: ("serial",), OFFER: ()},
}


def service_of(kind):
    """Return the service name for *kind*, or None if it has no service."""
    for name, roles in SERVICES.items():
        if kind in roles[USE] or kind in roles[OFFER]:
            return name
    return None


# The kinds in the order they became known: a picker lists them this way.
# Written out, because a MicroPython dict keeps no order.
_ORDER = [
    "audio.out", "audio.in", "midi.in", "midi.out", "net", "cast.target",
    "camera", "gamepad", "keys", "pointer", "assistant",
]

AVAILABLE = "available"
CONNECTED = "connected"
NEEDS_PAIRING = "needs pairing"
UNAVAILABLE = "unavailable"

#: What pairing or joining an endpoint asks a person for (`Endpoint.asks`):
#: a password (a Wi-Fi network) or a PIN (an older Bluetooth device).
PASSWORD = "password"
PIN = "pin"

#: Subscription events: the list of a kind's endpoints changed.
ENDPOINTS = "endpoints"
#: A kind's device endpoints, labels, states or enabled choices changed.
DEVICES = "devices"
#: An endpoint's state changed.
STATE = "state"
#: The kind's selection, or the pin on it, changed.
SELECTION = "selection"
#: Plug and play chose an endpoint. See `Registry.last_auto`.
AUTO = "auto"
#: A provider failed to start or stop a chosen endpoint; see `Endpoint.error`.
ERROR = "error"

_AUTO_KINDS = ("audio.out", "audio.in", "gamepad", "keys", "pointer", "midi.in")
_AUTO_CHOICE_KINDS = ("audio.out", "audio.in", "midi.in")


def add_kind(name, count=ONE, title=None, icon=None, group=None):
    """Make a new kind known, choosing `ONE` or `MANY` endpoints at a time.

    *title* is what a person calls it ("Storage"), and *icon* a Material
    Symbols name ("sd_card"); a picker shows the kind's name and `OTHER_ICON`
    without them. *group* is where a person finds it: one of `GROUPS`, or
    `SETTINGS`; `OTHER_GROUP` without one. Adding a kind that exists with the
    same count changes nothing but a title, icon or group given.

    Raises:
        ValueError: the kind exists with the other count.
    """
    if name in KINDS and KINDS[name] != count:
        raise ValueError("kind %r already chooses %s" % (name, "one" if KINDS[name] == ONE else "many"))
    KINDS[name] = count
    if name not in _ORDER:
        _ORDER.append(name)
    old = NAMES.get(name, (name, OTHER_ICON))
    NAMES[name] = (title or old[0], icon or old[1])
    if group is not None:
        GROUP[name] = group


def kinds():
    """Every kind known, in the order they became known: the built-in ones first."""
    return list(_ORDER)


def title(kind):
    """What a person calls *kind*: "Audio out" for ``audio.out``, or the kind's own name."""
    return NAMES.get(kind, (kind, OTHER_ICON))[0]


def icon(kind):
    """*kind*'s icon, a Material Symbols name; `OTHER_ICON` when it has none."""
    return NAMES.get(kind, (kind, OTHER_ICON))[1]


def group(kind):
    """Where a person finds *kind*: one of `GROUPS` ("Sound" for ``audio.out``),
    `SETTINGS` (``net``), or `OTHER_GROUP` for a kind added with none."""
    return GROUP.get(kind, OTHER_GROUP)


def grouped(group_name):
    """The kinds known in *group_name*, in the order `kinds` lists them."""
    return [k for k in _ORDER if group(k) == group_name]


class Conflict(Exception):
    """A choice would stop endpoints that are using the same resources.

    ``stops`` lists those endpoints, and ``resources`` the resources they share
    with the choice. Ask the person, then call `select` again with
    ``confirm=True`` to go ahead.
    """

    def __init__(self, kind, stops, resources):
        self.kind = kind
        self.stops = stops
        self.resources = resources
        super().__init__(
            "choosing %s stops %s (shares %s)"
            % (kind, ", ".join(ep.label for ep in stops), ", ".join(resources)),
        )


class Endpoint:
    """Something a provider found that the device can connect to.

    Attributes:
        id (str): stable across restarts, ``"<provider>:<local id>"``.
        label (str): what a person recognises: "Living room speaker".
        kind (str): the kind it belongs to.
        provider (Provider): the provider that found it.
        state (str): `AVAILABLE`, `CONNECTED`, `NEEDS_PAIRING` or `UNAVAILABLE`.
        caps (dict): what it can do, in the kind's own terms (rates,
            channels, a resolution); empty when the provider says nothing.
        resources (tuple): the shared resources it takes when chosen; the
            provider's own unless the endpoint names others.
        error (str or None): why the provider last failed to start or stop it.
        asks (str or None): what `Registry.pair` needs typed to pair or
            join it, `PASSWORD` or `PIN`; None when pairing asks nothing.
        device (str or None): the thing it is part of, when that thing is
            listed under more than one kind (a keyboard with a touchpad is
            under ``keys`` and ``pointer``). Endpoints of one device share
            its resources without stopping each other. For the device view,
            give them a shared "<transport>:<address>" id.
    """

    def __init__(self, provider, local_id, label, state=AVAILABLE, caps=None, resources=None, asks=None, device=None):
        self.provider = provider
        self.local_id = local_id
        self.id = "%s:%s" % (provider.name, local_id)
        self.kind = provider.kind
        self.label = label
        self.state = state
        self.caps = caps if caps is not None else {}
        self.resources = tuple(resources) if resources is not None else tuple(provider.resources)
        self.error = None
        self.asks = asks
        self.device = device

    def __repr__(self):
        return "<Endpoint %s %r %s>" % (self.id, self.label, self.state)


class Device:
    """A device with live endpoints or saved state in the registry.

    Its id is the shared endpoint device id. The name and transport come
    from its first endpoint, and the state reflects its most ready endpoint.
    A saved device without endpoints is `UNAVAILABLE` and has no services.
    """

    def __init__(self, id, name, transport, state, services):
        self.id = id
        self.name = name
        self.transport = transport
        self.state = state
        self.services = services


class Service:
    """One endpoint's service on a device.

    The key is the service name from `SERVICES` and the role is `USE` or
    `OFFER`. The enabled flag and state reflect the registry's choice and
    the endpoint's state when the service was listed.
    """

    def __init__(self, key, role, kind, endpoint, enabled, state):
        self.key = key
        self.role = role
        self.kind = kind
        self.endpoint = endpoint
        self.enabled = enabled
        self.state = state


class Provider:
    """One transport for one kind. Subclass it in the library that owns the transport.

    Set ``kind``, ``name`` (unique on the device, the first part of every
    endpoint id) and ``resources``, and write `scan`. A transport whose
    finding is slow writes `poll` too, and one that must do something when
    an endpoint is chosen or let go writes `apply`. One whose endpoints
    must be paired or joined first (Bluetooth, a Wi-Fi network) reports
    them as `NEEDS_PAIRING` and writes `pair`. One whose choice must not
    come back after a restart (it opens the device to the network, say)
    sets ``remember`` False, and the store never holds its endpoints; one
    that keeps some of its endpoints and not others writes `keeps`.
    Set ``scan_on_register`` to False to wait for an explicit refresh before
    scanning.

    Set ``transport`` to a transport name such as "usb", ``role`` to `USE`
    or `OFFER`, and ``pairs`` to True if the provider can discover peers for
    pairing. These attributes are optional.

    Set ``resource_group`` to a name when endpoints share a role across
    peers. Endpoints that need the same resource conflict unless they
    belong to the same group. If ``resource_group`` is None, the endpoint's
    device is its group.
    """

    kind = None
    name = None
    resources = ()
    resource_group = None
    remember = True
    scan_on_register = True
    transport = None
    role = None
    pairs = False

    def __init__(self, kind=None, name=None, resources=None):
        if kind is not None:
            self.kind = kind
        if name is not None:
            self.name = name
        if resources is not None:
            self.resources = tuple(resources)
        if not self.kind or not self.name:
            raise ValueError("a provider needs a kind and a name")
        if ":" in self.name:
            raise ValueError("a provider's name can't hold ':': %r" % self.name)

    def keeps(self, local_id):
        """True when the store keeps the endpoint *local_id* chosen across a
        restart; ``remember`` for every endpoint unless a provider says."""
        return self.remember

    def endpoint(self, local_id, label, state=AVAILABLE, caps=None, resources=None, asks=None, device=None):
        """An `Endpoint` of this provider, for `scan` and `poll` to return."""
        return Endpoint(self, local_id, label, state, caps, resources, asks, device)

    def scan(self):
        """The endpoints known now, as a list. It must return quickly; start
        anything slow here and report what it finds from `poll`."""
        return []

    def poll(self):
        """A new list of endpoints when something changed since the last
        call, or None. Called from the registry's `poll`."""
        return None

    def discover(self, on):
        """Start scanning for peers when *on* is True, stop when False.

        A provider with ``pairs`` enabled overrides this hook. Report
        unpaired peers through `poll` or `scan` with a device id and state
        `NEEDS_PAIRING`.
        """

    def apply(self, endpoint, chosen):
        """Start using *endpoint* when *chosen* is True, stop when False.

        Raise to refuse; the registry records the message on the endpoint.
        """

    def settled(self):
        """Finish work shared by the provider's endpoints after choices are applied.

        Called after a single selection or once after all choices in a batch
        are applied. Raise to report a failure on the provider's endpoints.
        """

    def pair(self, endpoint, secret=None):
        """Pair with or join *endpoint*, with the *secret* its ``asks`` named.

        Keep the secret yourself if it's needed again; the registry never
        stores it. Raise to refuse (a wrong password); the message is what
        a person sees. Pairing that takes a while may start here and report
        the endpoint's new state from `poll`.
        """
        raise ValueError("%s can't pair" % self.name)

    def forget(self, local_id):
        """Forget a peer's pairing if the provider keeps one."""

    def recall(self, local_id):
        """An endpoint for *local_id*, chosen before, that `scan` hasn't
        found, or None to leave the choice waiting (the default).

        A provider writes it when a device it can't find may still answer:
        a Bluetooth speaker paired before connects when called by its
        address, though a scan only finds it while it's in pairing mode.
        Whatever `scan` and `poll` return next must list the endpoint too.
        """
        return None

    def stop(self):
        """Release whatever the provider holds; called by `Registry.unregister`."""


class _Batch:
    def __init__(self, registry):
        self.registry = registry

    def __enter__(self):
        reg = self.registry
        if reg._batch_events is None:
            reg._batch_events = []
        reg._batch_depth += 1
        return reg

    def __exit__(self, *_exc):
        reg = self.registry
        reg._batch_depth -= 1
        if reg._batch_depth == 0:
            reg._flush_batch()


class _Restore:
    """Wait for saved choices before promoting arrivals seen during import."""

    def __init__(self, registry):
        self.registry = registry
        self.arrivals = {}
        self.restored = set()

    def __enter__(self):
        if self.registry._restoring is None:
            self.registry._restoring = self

    def __exit__(self, exc_type, *_exc):
        reg = self.registry
        if reg._restoring is not self:
            return
        reg._restoring = None
        if exc_type is None:
            for kind, endpoints in self.arrivals.items():
                if kind not in self.restored and reg.auto(kind):
                    reg._choose_new(kind, [ep for ep in endpoints if reg.find(ep.id) is ep
                                           and ep.state in (AVAILABLE, CONNECTED)])


class Registry:
    """Every provider's endpoints, the device's choices, the pins and the subscribers.

    Most programs use the module's own registry through the module-level
    functions. Make another for a test, or to keep a second set of choices.

    Args:
        store (str or None): a JSON file the choices are saved in and loaded
            from. `set_store` sets it later.
    """

    Device = Device
    Service = Service
    DEVICES = DEVICES
    AUTO = AUTO
    USE = USE
    OFFER = OFFER
    SERVICES = SERVICES
    service_of = staticmethod(service_of)

    def __init__(self, store=None):
        self._providers = []
        self._next = 0  # where a spread poll carries on
        self._found = {}  # provider name -> list of Endpoint
        self._chosen = {}  # kind -> list of ids; an empty list is a choice of nothing
        self._enabled = {}  # kind -> list of ids allowed in the choice
        # Loaded ids that haven't been checked by their provider yet.
        self._restored_choices = {}
        self._restored_enabled = {}
        self._pins = {}  # kind -> list of (owner, ids), the newest last
        self._applied = {}  # kind -> list of ids the providers have started
        self._subs = []  # (kind or None, callback)
        self._store = None
        self._restoring = None
        self._boot_ticks = {}  # enabled ids added by auto-choice before the first restore
        self._plug_and_play = boarddev.env_int("PLUG_AND_PLAY", 1) != 0
        self._auto = {}
        self._last_auto = {}
        self._picking = None  # stores and arrivals waiting for an active automatic pick
        self._declined = {}  # kind -> endpoint id left out by a manual choice
        self._device_settings = {}
        self._device_rows = {}  # device id -> (last name, endpoint ids, transport)
        self._batch_depth = 0
        self._batch_kinds = []
        self._batch_events = None
        self._batch_save = False
        if store:
            self.set_store(store)

    # -- providers -------------------------------------------------------------

    def register(self, provider):
        """Add *provider*, list what it knows now, and start any choice waiting on it.

        A provider with ``scan_on_register`` set to False waits for `refresh`.

        Raises:
            ValueError: another provider has the same name, or the kind is unknown.
        """
        if provider.kind not in KINDS:
            raise ValueError("unknown kind %r; add it with add_kind" % provider.kind)
        for p in self._providers:
            if p.name == provider.name:
                raise ValueError("a provider named %r is already registered" % provider.name)
        self._check_restored(provider)
        if KINDS[provider.kind] == ONE and provider.kind in self._chosen:
            self._chosen[provider.kind] = self._chosen[provider.kind][:1]
        self._providers.append(provider)
        self._found[provider.name] = []
        if getattr(provider, "scan_on_register", True):
            self._update(provider, provider.scan(), initial=True)
        if any(self.find(i) is None and i.split(":", 1)[0] == provider.name for i in self.selection(provider.kind)):
            self._settle(provider.kind)
        return provider

    def unregister(self, provider):
        """Remove *provider* and its endpoints, stopping any that were chosen.

        Their ids stay chosen, so they're used again when the provider returns.
        """
        if provider not in self._providers:
            return
        self._update(provider, [])
        self._providers.remove(provider)
        del self._found[provider.name]
        try:
            provider.stop()
        except Exception as exc:  # noqa: BLE001 - a provider's failure is reported, not raised
            _report("stop", provider.name, exc)

    def providers(self, kind=None):
        """The registered providers, of *kind* or of every kind."""
        return [p for p in self._providers if kind is None or p.kind == kind]

    def poll(self, spread=1):
        """Ask each provider for news; returns True when anything changed.

        Call it from a timer. A provider that raises is reported and skipped.

        Args:
            spread (int): ask only a 1/*spread* share of the providers,
                carrying on from where the last call stopped. A timer that
                calls it *spread* times as often asks each provider as often
                as before, and no call holds the board for the whole round.
        """
        providers = self._providers
        if spread > 1 and len(providers) > 1:
            n = len(providers)
            start = self._next % n
            # A share rounded up, and a round ends at the last provider, so
            # each one is asked once in every *spread* calls.
            end = min(n, start - (-n // spread))
            self._next = end % n
            providers = providers[start:end]
        else:
            providers = list(providers)
        changed = False
        for provider in providers:
            try:
                found = provider.poll()
            except Exception as exc:  # noqa: BLE001
                _report("poll", provider.name, exc)
                continue
            if found is not None:
                changed = self._update(provider, found) or changed
        return changed

    def refresh(self, kind=None):
        """Scan again now, every provider of *kind* or of every kind."""
        for provider in self.providers(kind):
            try:
                found = provider.scan()
            except Exception as exc:  # noqa: BLE001
                _report("scan", provider.name, exc)
                continue
            self._update(provider, found)

    def discover(self, on):
        """Start or stop discovery on every provider that sets ``pairs``.

        Call `poll` to receive scan results and `devices` to list peers
        by state and transport. A provider that raises is reported and skipped.
        """
        for provider in self.providers():
            if getattr(provider, "pairs", False):
                try:
                    provider.discover(on)
                except Exception as exc:  # noqa: BLE001
                    _report("discover", provider.name, exc)

    # -- endpoints -------------------------------------------------------------

    def endpoints(self, kind):
        """The endpoints of *kind* found so far, provider by provider in the
        order they registered."""
        _known(kind)
        out = []
        for provider in self._providers:
            if provider.kind == kind:
                out.extend(self._found[provider.name])
        return out

    def find(self, endpoint_id):
        """The `Endpoint` with this id, or None while it isn't found."""
        name = endpoint_id.split(":", 1)[0]
        for ep in self._found.get(name, ()):
            if ep.id == endpoint_id:
                return ep
        return None

    def devices(self, transport=None, *, include_saved=False):
        """List devices in provider and endpoint order.

        Args:
            transport (str or None): limit the list to this transport.
            include_saved (bool): append absent devices with a tick, setting or name.
        """
        groups = {}
        order = []
        for ep in self._device_endpoints(transport):
            if ep.device not in groups:
                groups[ep.device] = []
                order.append(ep.device)
            groups[ep.device].append(ep)
        devices = [self._device(groups[device_id]) for device_id in order]
        if include_saved:
            found = groups if transport is None else {ep.device for ep in self._device_endpoints()}
            ticked = self._ticked_ids()
            for device_id in _with_ids(self._device_settings, self._device_rows):
                if device_id not in found:
                    device = self._saved_device(device_id, ticked)
                    if device and (transport is None or device.transport == transport):
                        devices.append(device)
        return devices

    def find_device(self, id, *, include_saved=False):
        """Return one device, or None if it is outside the requested view.

        Args:
            id (str): the device's stable id.
            include_saved (bool): include an absent device with a tick, setting or name.
        """
        endpoints = [ep for ep in self._device_endpoints() if ep.device == id]
        if endpoints:
            return self._device(endpoints)
        return self._saved_device(id, self._ticked_ids()) if include_saved else None

    def services(self, device_id):
        """List the services on this device, or an empty list if it isn't found."""
        device = self.find_device(device_id)
        return device.services if device else []

    def enable(self, device_id, service, role, on=True, confirm=False):
        """Turn a device's service on or off for the given role.

        Turning it on chooses its endpoints for a MANY kind or an empty
        ONE kind. Turning it off removes them from the choice. Raises
        `Conflict` if choosing would stop another endpoint and *confirm*
        is False, or ValueError if the device has no such service.
        """
        by_kind = {}
        for item in self.services(device_id):
            if item.key == service and item.role == role:
                by_kind.setdefault(item.kind, []).append(item.endpoint.id)
        if not by_kind:
            raise ValueError("%s has no %s service for %s" % (device_id, service, role))
        self._toggle(by_kind, on, confirm, explicit=True)

    def forget(self, device_id):
        """Remove a device's settings, name, ticks and choices in one save.

        Ask providers of live endpoints to forget them too. An unknown
        device raises ValueError.
        """
        endpoints = [ep for ep in self._device_endpoints() if ep.device == device_id]
        if not endpoints and self._saved_device(device_id, self._ticked_ids()) is None:
            raise ValueError("%s isn't found" % device_id)
        row = self._device_rows.get(device_id)
        endpoint_ids = set(row[1]) if row else set()
        endpoint_ids.update(ep.id for ep in endpoints)
        by_kind = {}
        for kind, ids in self._enabled.items():
            remove = endpoint_ids.intersection(ids)
            if remove:
                by_kind[kind] = remove
        settings = self._device_settings.pop(device_id, None)
        self._device_rows.pop(device_id, None)
        try:
            self._toggle(by_kind, False)
        except Exception:
            if settings is not None:
                self._device_settings[device_id] = settings
            if row is not None:
                self._device_rows[device_id] = row
            raise
        if settings:
            self._notify(DEVICES, None)
        for ep in endpoints:
            forget = getattr(ep.provider, "forget", None)
            if forget is not None:
                forget(ep.local_id)

    def _device_endpoints(self, transport=None):
        for provider in self._providers:
            name = getattr(provider, "transport", None)
            if name and (transport is None or transport == name):
                for ep in self._found[provider.name]:
                    if ep.device:
                        yield ep

    def _device(self, endpoints):
        first = endpoints[0]
        states = {ep.state for ep in endpoints}
        state = UNAVAILABLE
        for candidate in (CONNECTED, AVAILABLE, NEEDS_PAIRING):
            if candidate in states:
                state = candidate
                break
        services = []
        for ep in endpoints:
            key = service_of(ep.kind)
            role = getattr(ep.provider, "role", None)
            if key is not None and ep.kind in SERVICES[key].get(role, ()):
                enabled = ep.id in self._enabled.get(ep.kind, ())
                services.append(Service(key, role, ep.kind, ep, enabled, ep.state))
        name = first.caps.get("device_name", first.label)
        return Device(first.device, name, first.provider.transport, state, services)

    def _ticked_ids(self):
        return {i for ids in self._enabled.values() for i in ids}

    def _saved_device(self, device_id, ticked):
        settings = self._device_settings.get(device_id, {})
        row = self._device_rows.get(device_id)
        if settings or (row and ticked.intersection(row[1])):
            name, _, transport = row or (device_id, (), device_id.split(":", 1)[0])
            return Device(device_id, settings.get("name") or name, transport, UNAVAILABLE, [])

    def _remember_device_rows(self):
        # An endpoint id names its provider, which can differ from its device.
        ticked = self._ticked_ids()
        if not (ticked or self._device_settings or self._device_rows):
            return
        live = {}
        first = {}
        owners = {}
        for ep in self._device_endpoints():
            owners[ep.id] = ep.device
            first.setdefault(ep.device, ep)
            if ep.id in ticked or ep.device in self._device_settings:
                row = live.get(ep.device)
                if row is None:
                    head = first[ep.device]
                    name = head.caps.get("device_name", head.label)
                    row = live[ep.device] = (name, set(), head.provider.transport)
                row[1].add(ep.id)
        for device_id, (name, ids, transport) in self._device_rows.items():
            kept = {i for i in ids if owners.get(i, device_id) == device_id}
            if device_id in live:
                live[device_id][1].update(kept)
            else:
                live[device_id] = (name, kept, transport)
        self._device_rows = live

    def pair_device(self, id, secret=None):
        """Pair a device through its first endpoint that needs pairing.

        Pass the secret named by the endpoint's ``asks`` flag. Pairing
        leaves the device's services off and sends a `DEVICES` event.

        Raises:
            ValueError: the device isn't found, doesn't need pairing or the
                provider refuses to pair.
        """
        endpoints = [ep for ep in self._device_endpoints() if ep.device == id]
        if not endpoints:
            raise ValueError("%s isn't found" % id)
        if self._device(endpoints).state != NEEDS_PAIRING:
            raise ValueError("%s doesn't need pairing" % id)
        peer = next(ep for ep in endpoints if ep.state == NEEDS_PAIRING)
        row = self._device_rows.get(id)
        endpoint_ids = set(row[1]) if row else set()
        endpoint_ids.update(ep.id for ep in endpoints)
        with self.batch():
            self.pair(peer.id, secret if peer.asks else None)
            endpoint_ids.update(ep.id for ep in self._device_endpoints() if ep.device == id)
            by_kind = {}
            for kind, ids in self._enabled.items():
                remove = endpoint_ids.intersection(ids)
                if remove:
                    by_kind[kind] = remove
            if by_kind:
                self._toggle(by_kind, False)
            self._notify(DEVICES, peer.kind)

    def pair(self, endpoint_id, secret=None):
        """Pair with or join the endpoint *endpoint_id* through its provider,
        then scan that provider again; returns the endpoint.

        *secret* is what the endpoint's ``asks`` names, typed by a person.
        It goes to the provider and nowhere else. Pairing doesn't choose
        the endpoint: `select` it after.

        Raises:
            ValueError: no such endpoint is found, or the provider refused
                (a wrong password); the message says why.
        """
        ep = self.find(endpoint_id)
        if ep is None:
            raise ValueError("%s isn't found" % endpoint_id)
        ep.provider.pair(ep, secret)
        try:
            found = ep.provider.scan()
        except Exception as exc:  # noqa: BLE001
            _report("scan", ep.provider.name, exc)
        else:
            self._update(ep.provider, found)
        return self.find(endpoint_id) or ep

    # -- choices ---------------------------------------------------------------

    def auto(self, kind):
        """Whether plug and play is on for *kind*.

        ``PLUG_AND_PLAY = 0`` in settings.toml overrides every kind.
        """
        _known(kind)
        return self._plug_and_play and self._auto.get(kind, kind in _AUTO_KINDS)

    def set_auto(self, kind, on):
        """Save whether *kind* uses plug and play for future arrivals."""
        _known(kind)
        self._auto[kind] = bool(on)
        self._save()
        self._notify(DEVICES, kind)

    def last_auto(self, kind):
        """The automatic choice since the last manual pick or restore, or None.

        Returns ``(new_id, previous_ids)`` when there is a choice to undo.
        """
        _known(kind)
        change = self._last_auto.get(kind)
        if change is not None:
            return change[0], list(change[1])
        return None

    def enabled(self, kind):
        """The enabled endpoint ids for *kind*, including those waiting to be found."""
        _known(kind)
        return list(self._enabled.get(kind, ()))

    def chosen(self, kind):
        """The device's choice for *kind* as a list of ids, found or not, ignoring pins."""
        _known(kind)
        return list(self._chosen.get(kind, ()))

    def pinned(self, kind):
        """``(owner, ids)`` of the pin in force on *kind*, or None."""
        _known(kind)
        pins = self._pins.get(kind)
        if not pins:
            return None
        owner, ids = pins[-1]
        return owner, list(ids)

    def selection(self, kind):
        """The ids in force for *kind*: the newest pin's, or the device's choice."""
        pin = self.pinned(kind)
        return pin[1] if pin else self.chosen(kind)

    def selected(self, kind):
        """The chosen endpoints of *kind* that are found, in choice order.

        For a `ONE` kind this is a list of at most one; take ``[0]`` when it isn't empty.
        """
        out = []
        for i in self.selection(kind):
            ep = self.find(i)
            if ep is not None:
                out.append(ep)
        return out

    def conflicts(self, kind, ids):
        """What choosing *ids* for *kind* would stop: ``(endpoints, resources)``.

        When two of *ids* need the same resource, the later one wins and
        the earlier is among the endpoints stopped. Only found endpoints
        count, on both sides.
        """
        ids = self._ids(kind, ids)
        # When two endpoints in the choice conflict, keep the later one.
        stops = []
        shared = []
        kept = []
        for i in reversed(ids):
            ep = self.find(i)
            if ep is None:
                continue
            hit = [r for r in ep.resources if any(r in k.resources and not _shares_resources(k, ep) for k in kept)]
            if hit:
                stops.insert(0, ep)
                shared.extend(r for r in hit if r not in shared)
            else:
                kept.append(ep)
        taking = []
        groups = []
        for ep in reversed(kept):
            taking.extend(r for r in ep.resources if r not in taking)
            group = _resource_group(ep)
            if group is not None:
                groups.append(group)
        replacing = self.selection(kind)
        for other in KINDS:
            for i in self.selection(other):
                if other == kind and (i in ids or i in replacing):
                    continue
                ep = self.find(i)
                if ep is None or _resource_group(ep) in groups:
                    continue
                hit = [r for r in ep.resources if r in taking]
                if hit:
                    stops.append(ep)
                    shared.extend(r for r in hit if r not in shared)
        return stops, shared

    def batch(self):
        """Apply a group of choices when the outermost ``with`` block exits.

        Choices are recorded as you make them, including before an exception
        leaves the block. Providers apply the final choices, finish shared
        work, then subscribers hear about the changes.
        """
        return _Batch(self)

    def select(self, kind, ids, confirm=False):
        """Choose *ids* (one id, a list, or None for nothing) for *kind*, for the whole device.

        The providers start the new endpoints and stop the old ones, the
        choice is saved and its endpoints enabled. While a pin is in
        force the choice is saved but the pin's endpoints stay in use.
        A present automatic endpoint left out of the choice is declined
        until it is chosen explicitly or disappears from the provider's list.

        Args:
            confirm (bool): go ahead even when the choice stops other
                endpoints. Of two ids that need the same resource, the
                earlier is left out of the choice.

        Raises:
            Conflict: the choice stops endpoints using the same resources,
                and *confirm* is False. Nothing has changed.
            ValueError: more than one id for a `ONE` kind.
        """
        self._select(kind, ids, confirm, explicit=True)

    def _select(self, kind, ids, confirm, *, explicit):
        if not explicit and self._picking is None:
            raise RuntimeError("automatic selection requires an active pick")
        ids = self._make_room(kind, self._ids(kind, ids), confirm)
        if not explicit and self._picking[0]:
            return
        enabled = self.enabled(kind)
        self._enabled[kind] = _with_ids(enabled, ids)
        if explicit:
            if self._boot_ticks is not None:
                self._boot_ticks.pop(kind, None)
            self._last_auto.pop(kind, None)
            if self._declined.get(kind) in ids:
                self._declined.pop(kind, None)
            if kind in _AUTO_CHOICE_KINDS:
                self._decline_present(kind, (ep.id for ep in self.endpoints(kind)), ids)
            self._restored_choices.pop(kind, None)
            self._mark_explicit(kind, ids)
        self._chosen[kind] = ids
        if explicit:
            self._save()
        self._settle(kind)
        if explicit and enabled != self._enabled[kind] and any(
                ep.kind == kind and ep.id in ids and ep.id not in enabled for ep in self._device_endpoints()):
            self._notify(DEVICES, kind)

    def pin(self, kind, ids, owner, confirm=False):
        """Use *ids* for *kind* while *owner* (an app's name) runs, whatever the device's choice.

        The newest pin on a kind wins. Raises as `select` does.
        """
        ids = self._make_room(kind, self._ids(kind, ids), confirm)
        pins = [p for p in self._pins.get(kind, ()) if p[0] != owner]
        pins.append((owner, ids))
        self._pins[kind] = pins
        self._settle(kind)

    def unpin(self, owner, kind=None):
        """Lift *owner*'s pin on *kind*, or all of its pins; the device's choice returns."""
        for k in list(self._pins):
            if kind is not None and k != kind:
                continue
            pins = [p for p in self._pins[k] if p[0] != owner]
            if len(pins) != len(self._pins[k]):
                if pins:
                    self._pins[k] = pins
                else:
                    del self._pins[k]
                self._settle(k)

    # -- subscriptions ---------------------------------------------------------

    def subscribe(self, kind, callback):
        """Call ``callback(event, kind)`` when *kind* changes, or every kind when None.

        The event is `ENDPOINTS`, `DEVICES`, `STATE`, `SELECTION`, `AUTO` or `ERROR`.
        Returns *callback*, for `unsubscribe`.
        """
        if kind is not None:
            _known(kind)
        self._subs.append((kind, callback))
        return callback

    def unsubscribe(self, callback):
        """Stop calling *callback*, for every kind it was subscribed to."""
        self._subs = [s for s in self._subs if s[1] is not callback]

    # -- the store -------------------------------------------------------------

    def device_setting(self, device_id, key, default=None):
        """Read a device's setting, including before it is discovered.

        Args:
            device_id (str): the device's stable id.
            key (str): the setting to read.
            default: the value to return when the setting is absent.

        Returns:
            The saved value, or *default*.
        """
        settings = self._device_settings.get(device_id)
        return settings.get(key, default) if isinstance(settings, dict) else default

    def set_device_setting(self, device_id, key, value):
        """Set or clear one device setting and save it with the registry's choices.

        Args:
            device_id (str): the device's stable id.
            key (str): the setting to update.
            value: None to clear the setting, or a JSON value when using a
                store. With no store, the setting is held in memory.
        """
        settings = self._device_settings
        old = settings.get(device_id)
        updated = dict(old) if isinstance(old, dict) else {}
        if value is None:
            updated.pop(key, None)
        else:
            updated[key] = value
        if not updated.get("name"):
            updated.pop("name", None)
        if updated:
            settings[device_id] = updated
        else:
            settings.pop(device_id, None)
        try:
            self._save()
        except Exception:
            if old is None:
                settings.pop(device_id, None)
            else:
                settings[device_id] = old
            raise
        old = old or {}
        if bool(old) != bool(updated) or old.get("name") != updated.get("name"):
            self._notify(DEVICES, None)

    def set_store(self, path, *, on_save=None):
        """Restore choices, enabled ids, declined arrivals and device settings without saving.

        Args:
            path (str or dict): a JSON file path or a decoded store. A file
                applies provider retention rules to choices and enabled ids.
                A decoded store adds its enabled ids to the in-memory ticks
                as supplied, and merges device settings by key.
            on_save (callable or None): write a full snapshot on each save
                or once at the end of a batch that saves. A file path sets a
                file writer by default. A dict alone keeps the current writer.

        A conflicting choice is skipped. Saved choices wait for their
        providers and start if `Provider.keeps` allows them. An empty list
        in the store is an explicit choice of nothing.
        A restore requested during an automatic pick is applied before that
        pick's batch is committed.
        """
        if self._picking is not None:
            self._picking[0].append((path, on_save))
            return
        with _Restore(self):
            decoded = isinstance(path, dict)
            saved = path if decoded else _load(path)
            if on_save is not None or not decoded:
                self._store = on_save if on_save is not None else path
            boot_ticks = self._boot_ticks or {}
            self._boot_ticks = None
            with self.batch():
                self._import_store(saved, decoded, boot_ticks)

    def _import_store(self, saved, decoded, boot_ticks):
        auto = saved.get("auto")
        previous_auto = self._auto
        self._auto = dict(previous_auto) if decoded else {}
        if isinstance(auto, dict):
            self._auto.update({kind: on for kind, on in auto.items() if isinstance(kind, str) and isinstance(on, bool)})
        declined = saved.get("declined")
        if not decoded:
            self._declined.clear()
        if isinstance(declined, dict):
            self._declined.update({kind: i for kind, i in declined.items()
                                   if isinstance(kind, str) and isinstance(i, str)})
        for kind in KINDS:
            default = kind in _AUTO_KINDS
            if self._plug_and_play and previous_auto.get(kind, default) != self._auto.get(kind, default):
                self._notify(DEVICES, kind)
        old_devices = self._device_settings
        devices = saved.get("devices", {})
        self._device_settings = dict(old_devices) if decoded else {}
        if isinstance(devices, dict):
            for device_id, settings in devices.items():
                if isinstance(settings, dict):
                    previous = self._device_settings.get(device_id, {})
                    updated = dict(previous)
                    updated.update(_copy_settings(settings))
                    if not updated.get("name"):
                        updated.pop("name", None)
                    if updated:
                        self._device_settings[device_id] = updated
                    else:
                        self._device_settings.pop(device_id, None)
        if not decoded:
            self._device_rows.clear()
        rows = saved.get("_device_rows")
        if isinstance(rows, dict):
            for device_id, row in rows.items():
                if (isinstance(device_id, str) and isinstance(row, (list, tuple)) and len(row) in (2, 3)
                        and isinstance(row[0], str) and isinstance(row[1], (list, tuple))):
                    transport = row[2] if len(row) == 3 else device_id.split(":", 1)[0]
                    self._device_rows[device_id] = (row[0], {i for i in row[1] if isinstance(i, str)}, transport)
        if any(old_devices.get(device_id) != self._device_settings.get(device_id)
               for device_id in _with_ids(old_devices, self._device_settings)):
            self._notify(DEVICES, None)
        choices = saved.get("selection")
        enabled = saved.get("enabled")
        choices = choices if isinstance(choices, dict) else {}
        enabled = enabled if isinstance(enabled, dict) else {}
        by_name = {p.name: p for p in self._providers}
        for kind in _with_ids(choices, enabled):
            chosen, allowed = choices.get(kind), enabled.get(kind)
            if not isinstance(chosen, list) and not isinstance(allowed, list):
                continue
            provisional = ()
            if isinstance(chosen, list):
                ids, pending = _restore_ids(by_name, chosen)
                ids = _with_ids((), ids[:1] if KINDS.get(kind) == ONE else ids)
                if (chosen and not ids) or (kind in KINDS and self.conflicts(kind, ids)[0]):
                    chosen = None
                else:
                    self._chosen[kind] = ids
                    self._restored_choices[kind] = pending.intersection(ids)
                    self._restoring.restored.add(kind)
                    provisional = boot_ticks.get(kind, ())
                    self._last_auto.pop(kind, None)
                    if self._batch_events is not None and (AUTO, kind) in self._batch_events:
                        self._batch_events.remove((AUTO, kind))
            before = self._enabled.get(kind, [])
            ids = [i for i in before if i not in provisional]
            pending = self._restored_enabled.get(kind, set())
            if isinstance(allowed, list):
                if decoded:
                    ids = _with_ids(ids, allowed)
                    pending = pending.difference(allowed)
                else:
                    ids, pending = _restore_ids(by_name, allowed)
            self._enabled[kind] = _with_ids(ids, self._chosen.get(kind, ()))
            # Older stores have choices without a separate enabled list.
            self._restored_enabled[kind] = pending.union(
                i for i in self._restored_choices.get(kind, ()) if i not in ids
            )
            if isinstance(chosen, list) and kind in KINDS:
                self._settle(kind)
            if kind in KINDS and before != self._enabled[kind]:
                self._notify(DEVICES, kind)
        self._remember_device_rows()

    # -- inside ----------------------------------------------------------------

    def _check_restored(self, provider):
        """Check saved ids before a late provider scans or starts."""
        kind = provider.kind
        choices = self._restored_choices.get(kind, set())
        enabled = self._restored_enabled.get(kind, set())
        prefix = provider.name + ":"
        checked = {i for i in choices.union(enabled) if i.startswith(prefix)}
        if not checked:
            return
        rejected = {i for i in checked if not provider.keeps(i[len(prefix):])}
        self._drop_chosen(kind, rejected.intersection(choices))
        kept = [i for i in self._enabled.get(kind, ()) if i not in rejected or i not in enabled]
        self._enabled[kind] = _with_ids(kept, self._chosen.get(kind, ()))
        choices.difference_update(checked)
        enabled.difference_update(checked)

    def _drop_chosen(self, kind, removed):
        """Drop invalid or displaced ids without choosing silence."""
        chosen = self._chosen.get(kind, ())
        if not chosen or not removed:
            return
        kept = [i for i in chosen if i not in removed]
        if kept:
            self._chosen[kind] = kept
        else:
            self._chosen.pop(kind, None)
            self._restored_choices.pop(kind, None)
            if self._restoring is not None:
                self._restoring.restored.discard(kind)

    def _mark_explicit(self, kind, ids):
        for pending in (self._restored_choices, self._restored_enabled):
            if kind in pending:
                pending[kind].difference_update(ids)

    def _decline_present(self, kind, candidates, chosen):
        # Keep the last viable arrival, as _choose_new does when it reports Undo.
        declined = self._declined.get(kind)
        latest = None
        for endpoint_id in candidates:
            if endpoint_id == declined or endpoint_id in chosen:
                continue
            ep = self.find(endpoint_id)
            if ep is None or not ep.device or ep.state not in (AVAILABLE, CONNECTED) or not _auto_provider(ep.provider):
                continue
            if ep.provider.transport in ("bt", "ble") and ep.state != CONNECTED:
                continue
            want = _auto_selection(kind, chosen, endpoint_id)
            if not self.conflicts(kind, want)[0]:
                chosen = want
                latest = endpoint_id
        if latest is not None:
            self._declined[kind] = latest

    def _toggle(self, by_kind, on, confirm=False, *, explicit=False):
        choices = {}
        for kind, ids in by_kind.items():
            chosen = self._chosen.get(kind, [])
            if not on:
                want = [i for i in chosen if i not in ids]
            elif KINDS[kind] == MANY:
                want = _with_ids(chosen, ids)
            else:
                want = chosen or ids[:1]
            if want != chosen:
                choices[kind] = want
        if on and not confirm:
            # A tick can choose more than one kind. Check for refusals first.
            for kind, want in choices.items():
                self._make_room(kind, want, False)
        changed = {}
        for kind, ids in by_kind.items():
            before = self._enabled.get(kind, [])
            after = _with_ids(before, ids) if on else [i for i in before if i not in ids]
            if before != after:
                self._enabled[kind] = after
                changed[kind] = before
        if on and confirm:
            for kind, want in choices.items():
                self._chosen[kind] = self._make_room(kind, want, True)
        else:
            previous = {kind: self._chosen[kind] for kind in choices if kind in self._chosen}
            self._chosen.update(choices)
        for kind in choices:
            if on and self._declined.get(kind) in self._chosen[kind]:
                self._declined.pop(kind, None)
        old_declined = self._declined.copy() if explicit and not on else None
        if old_declined is not None:
            for kind, ids in by_kind.items():
                if kind in _AUTO_CHOICE_KINDS:
                    self._decline_present(kind, ids, self._chosen.get(kind, ()))
        try:
            self._save()
        except Exception:
            if old_declined is not None:
                self._declined = old_declined
            if not on:
                self._enabled.update(changed)
                self._chosen.update(previous)
            raise
        for kind in choices:
            self._last_auto.pop(kind, None)
        for kind, ids in by_kind.items():
            if self._boot_ticks is not None and kind in self._boot_ticks:
                self._boot_ticks[kind].difference_update(ids)
            self._mark_explicit(kind, ids)
        for kind in choices:
            if kind in KINDS:
                self._settle(kind)
        for kind in changed:
            self._notify(DEVICES, kind)

    def _ids(self, kind, ids):
        _known(kind)
        if ids is None:
            ids = []
        elif isinstance(ids, str):
            ids = [ids]
        else:
            ids = list(ids)
        if KINDS[kind] == ONE and len(ids) > 1:
            raise ValueError("%s takes one endpoint at a time, not %d" % (kind, len(ids)))
        out = []
        for i in ids:
            if i not in out:
                out.append(i)
        return out

    def _make_room(self, kind, ids, confirm):
        """Stop what *ids* would stop, or raise `Conflict`; returns the ids that stay chosen."""
        stops, shared = self.conflicts(kind, ids)
        if not stops:
            return ids
        if not confirm:
            raise Conflict(kind, stops, shared)
        for ep in stops:
            if ep.id in ids:
                ids = [i for i in ids if i != ep.id]
                continue
            k = ep.kind
            self._drop_chosen(k, (ep.id,))
            if k in self._pins:
                for idx, (owner, pids) in enumerate(self._pins[k]):
                    if ep.id in pids:
                        self._pins[k][idx] = (owner, [i for i in pids if i != ep.id])
            if k != kind:
                self._settle(k)
        self._save()
        return ids

    def _settle(self, kind):
        """Start and stop endpoints so the providers match the selection, then tell subscribers."""
        if self._batch_depth:
            if kind not in self._batch_kinds:
                self._batch_kinds.append(kind)
            return
        if self._batch_events is not None:
            self._settle_kinds([kind])
        else:
            with self.batch():
                self._batch_kinds.append(kind)

    def _wanted(self, kind):
        for i in self.selection(kind):
            if self.find(i) is None:
                self._recall(i)
        return [i for i in self.selection(kind) if self.find(i) is not None]

    def _stop_unwanted(self, kind, want):
        errors = False
        had = self._applied.get(kind, [])
        for i in had:
            if i not in want:
                ep = self.find(i)
                if ep is not None:
                    errors = self._apply(ep, False) or errors
        self._applied[kind] = [i for i in had if i in want]
        return errors

    def _start_wanted(self, kind, want, errors):
        had = self._applied[kind]
        applied = []
        for i in want:
            ep = self.find(i)
            if i in had:
                applied.append(i)
            elif not self._apply(ep, True):
                applied.append(i)
            else:
                errors = True
        self._applied[kind] = applied
        self._notify(SELECTION, kind)
        if errors:
            self._notify(ERROR, kind)

    def _flush_batch(self):
        kinds, self._batch_kinds = self._batch_kinds, []
        try:
            if self._batch_save:
                self._batch_save = False
                self._save()
            if kinds:
                self._settle_kinds(kinds)
        finally:
            events, self._batch_events = self._batch_events, None
            for event, kind in events:
                self._notify(event, kind)

    def _settle_kinds(self, kinds):
        before = {i for ids in self._applied.values() for i in ids}
        wants = [self._wanted(kind) for kind in kinds]
        errors = [self._stop_unwanted(kind, want) for kind, want in zip(kinds, wants)]
        for kind, want, error in zip(kinds, wants, errors):
            self._start_wanted(kind, want, error)
        for provider in list(self._providers):
            self._settled(provider, before)

    def _settled(self, provider, before):
        settled = getattr(provider, "settled", None)
        if settled is None:
            return
        try:
            settled()
        except Exception as exc:  # noqa: BLE001 - other providers can still settle
            applied = self._applied.get(provider.kind, [])
            message = str(exc) or exc.__class__.__name__
            for ep in self._found.get(provider.name, ()):
                if ep.id in applied or ep.id in before:
                    ep.error = message
                    if ep.id in applied:
                        applied.remove(ep.id)
            self._notify(ERROR, provider.kind)

    def _recall(self, endpoint_id):
        """Ask the provider of a chosen id it hasn't found for its endpoint."""
        name, _, local_id = endpoint_id.partition(":")
        for provider in self._providers:
            if provider.name != name:
                continue
            try:
                ep = provider.recall(local_id)
            except Exception as exc:  # noqa: BLE001 - the choice keeps waiting
                _report("recall", name, exc)
                return
            if ep is not None and ep.id == endpoint_id:
                self._found[name].append(ep)
                self._notify(ENDPOINTS, provider.kind)
                if ep.device and getattr(provider, "transport", None):
                    self._remember_device_rows()
                    self._notify(DEVICES, provider.kind)
            return

    def _apply(self, ep, chosen):
        """Have the provider start or stop *ep*; True when it failed."""
        try:
            ep.provider.apply(ep, chosen)
        except Exception as exc:  # noqa: BLE001
            ep.error = str(exc) or exc.__class__.__name__
            return True
        ep.error = None
        return False

    def _choose_new(self, kind, arrivals):
        if self._picking is not None:
            self._picking[1].setdefault(kind, []).extend(arrivals)
            return False
        notice = (AUTO, kind)
        stores, queued = [], {}
        with self.batch():
            self._picking = (stores, queued)
            previous = self._chosen.get(kind)
            enabled = self._enabled.get(kind)
            last_auto = self._last_auto.get(kind)
            already_notified = notice in self._batch_events
            latest = False
            pick_finished = False
            try:
                if kind != "audio.in" or "bt-in:sink" not in ((previous or []) + self.selection(kind)):
                    latest = self._pick_arrivals(kind, arrivals, previous or [])
                pick_finished = True
                if latest and not stores:
                    if self._boot_ticks is not None and self._store is None:
                        self._boot_ticks.setdefault(kind, set()).update(
                            i for i in self._enabled[kind] if i not in (enabled or ()))
                    self._save()
            finally:
                if stores:
                    # Discard the tentative choice and its Undo record before
                    # replaying arrivals with the restored settings.
                    for mapping, before in ((self._chosen, previous), (self._enabled, enabled),
                                            (self._last_auto, last_auto)):
                        if before is None:
                            mapping.pop(kind, None)
                        else:
                            mapping[kind] = before
                    if not already_notified and notice in self._batch_events:
                        self._batch_events.remove(notice)
                    if pick_finished:
                        queued[kind] = list(arrivals) + queued.get(kind, [])
                self._picking = None
                if stores or queued:
                    restore = _Restore(self)
                    with restore:
                        restore.arrivals.update(queued)
                        for path, on_save in stores:
                            self.set_store(path, on_save=on_save)
        return latest

    def _pick_arrivals(self, kind, arrivals, previous):
        chosen = previous
        latest = None
        declined = self._declined.get(kind)
        for ep in arrivals:
            if ep.id == declined or ep.id in previous or ep.id in chosen:
                continue
            want = _auto_selection(kind, chosen, ep.id)
            try:
                self._select(kind, want, confirm=False, explicit=False)
            except Conflict:
                continue
            if self._picking[0]:
                return False
            chosen = want
            latest = ep
        if latest is None:
            return False
        if (AUTO, kind) in self._batch_events and kind in self._last_auto:
            previous = self._last_auto[kind][1]
        self._last_auto[kind] = (latest.id, previous)
        self._notify(AUTO, kind)
        return True

    def _update(self, provider, found, *, initial=False):
        """Take a provider's new list, keeping Endpoint objects for ids it still has."""
        old = self._found.get(provider.name, [])
        transport = getattr(provider, "transport", None)
        old_devices = _device_rows(old) if transport else None
        olds = {ep.id: ep for ep in old}
        kind = provider.kind
        # A registration scan inventories devices already present at startup.
        auto = (_auto_provider(provider) and kind in _AUTO_CHOICE_KINDS and self._plug_and_play
                and (self._restoring is not None or self.auto(kind))
                and (not initial or kind not in self._restored_choices))
        bluetooth = kind in _AUTO_CHOICE_KINDS and transport in ("bt", "ble")
        bonded = getattr(provider, "_auto_bonded", None) if bluetooth else None
        new = []
        arrivals = []
        list_changed = len(found) != len(old)
        state_changed = False
        for ep in found:
            prev = olds.get(ep.id)
            appeared = prev is None or prev.device != ep.device
            if bluetooth:
                connected = ep.state == CONNECTED
                # apply() can change the endpoint state without changing the link.
                appeared = connected and (appeared or not getattr(prev, "_auto_connected", False))
                cached = prev if prev is not None else ep
                cached._auto_connected = connected
                if appeared and auto and ep.device and bonded is not None and ep.id not in self._chosen.get(kind, ()):
                    appeared = bonded(ep)
            if auto and appeared and ep.device and ep.state in (AVAILABLE, CONNECTED):
                arrivals.append(ep)
            if prev is None:
                list_changed = True
                new.append(ep)
                continue
            if prev.state != ep.state:
                state_changed = True
            if prev.label != ep.label:
                list_changed = True
            prev.state = ep.state
            prev.label = ep.label
            prev.caps = ep.caps
            prev.resources = ep.resources
            prev.asks = ep.asks
            prev.device = ep.device
            new.append(prev)
        if not list_changed:
            list_changed = [e.id for e in new] != [e.id for e in old]
        # Endpoints that went away are stopped before they're forgotten.
        gone = [ep for ep in old if ep.id not in [e.id for e in new]]
        for ep in gone:
            if ep.id in self._applied.get(kind, ()):
                self._apply(ep, False)
                self._applied[kind] = [i for i in self._applied[kind] if i != ep.id]
        self._found[provider.name] = new
        # An empty startup scan may precede discovery. Clear on an observed departure.
        if any(ep.id == self._declined.get(kind) for ep in gone):
            del self._declined[kind]
            self._save()
        devices_changed = bool(transport) and old_devices != _device_rows(new)
        if devices_changed:
            self._remember_device_rows()
        if arrivals:
            arrivals = [olds.get(ep.id, ep) for ep in arrivals]
            if self._restoring is not None:
                self._restoring.arrivals.setdefault(kind, []).extend(arrivals)
                arrivals = []
        promoted = bool(arrivals) and self._choose_new(kind, arrivals)
        if list_changed:
            self._notify(ENDPOINTS, kind)
        if devices_changed:
            self._notify(DEVICES, kind)
        if not promoted and list_changed and (gone or any(e.id in self.selection(kind) for e in new)):
            self._settle(kind)
        if state_changed:
            self._notify(STATE, kind)
        return list_changed or state_changed or devices_changed

    def _notify(self, event, kind):
        if self._batch_events is not None:
            notice = (event, kind)
            if notice not in self._batch_events:
                self._batch_events.append(notice)
            return
        for k, callback in list(self._subs):
            if k is None or k == kind:
                try:
                    callback(event, kind)
                except Exception as exc:  # noqa: BLE001 - one subscriber can't stop the rest
                    _report("subscriber", kind, exc)

    def _save(self):
        if self._batch_depth:
            self._batch_save = True
            return
        self._remember_device_rows()
        settings = self._device_settings
        ticked = self._ticked_ids()
        self._device_rows = {device_id: row for device_id, row in self._device_rows.items()
                             if device_id in settings or ticked.intersection(row[1])}
        callback = callable(self._store)
        if callback or self._store:
            by_name = {p.name: p for p in self._providers}
            data = {"devices": _copy_settings(settings) if callback else settings, "auto": dict(self._auto)}
            if self._declined:
                data["declined"] = dict(self._declined)
            for key, source in (("selection", self._chosen), ("enabled", self._enabled)):
                data[key] = {kind: [i for i in ids if callback or _kept(by_name, i)] for kind, ids in source.items()}
            saved_ticks = {i for ids in data["enabled"].values() for i in ids}
            rows = {device_id: [name, sorted(saved_ticks.intersection(ids)), transport]
                    for device_id, (name, ids, transport) in self._device_rows.items()
                    if device_id in settings or saved_ticks.intersection(ids)}
            if rows:
                data["_device_rows"] = rows
            if callback:
                self._store(data)
            else:
                _dump(self._store, data)


def _copy_settings(value):
    if isinstance(value, dict):
        return {key: _copy_settings(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_copy_settings(item) for item in value]
    return value


def _with_ids(ids, added):
    out = list(ids)
    for i in added:
        if i not in out:
            out.append(i)
    return out


def _auto_selection(kind, chosen, endpoint_id):
    if kind == "audio.in":
        return [endpoint_id]
    if kind == "midi.in":
        return chosen + [endpoint_id]
    return [endpoint_id] + chosen


def _auto_provider(provider):
    return (getattr(provider, "transport", None) and provider.role != OFFER
            and not getattr(provider, "_auto_discovery_only", False))


def _resource_group(endpoint):
    # One physical peer can take several independent roles on this board.
    group = endpoint.provider.resource_group
    return endpoint.device if group is None else group


def _shares_resources(first, second):
    group = _resource_group(first)
    return group is not None and group == _resource_group(second)


def _device_rows(endpoints):
    return [(ep.device, ep.id, ep.label, ep.state, ep.caps.get("device_name")) for ep in endpoints if ep.device]


def _restore_ids(by_name, ids):
    kept = []
    pending = set()
    for raw in ids:
        endpoint_id = str(raw)
        name, _, local = endpoint_id.partition(":")
        provider = by_name.get(name)
        if provider is None:
            pending.add(endpoint_id)
        if provider is None or provider.keeps(local):
            kept.append(endpoint_id)
    return kept, pending


def _kept(by_name, endpoint_id):
    # An id whose provider isn't registered yet is kept, as it was saved.
    name, _, local = endpoint_id.partition(":")
    provider = by_name.get(name)
    return provider is None or provider.keeps(local)


def _known(kind):
    if kind not in KINDS:
        raise ValueError("unknown kind %r" % kind)


def _report(what, who, exc):
    boarddev.log("endpointkit", "%s %s failed." % (who, what), exc, trace=True)


def _load(path):
    if json is None:
        return {}
    try:
        with open(path) as f:
            data = json.load(f)
    except OSError:
        return {}
    except ValueError as exc:
        boarddev.log("endpointkit", "%s isn't JSON. Starting with no saved choices." % path, exc)
        return {}
    return data if isinstance(data, dict) else {}


def _dump(path, data):
    if json is None:
        raise OSError("this build has no json module, so choices can't be saved")
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f)
    replace = getattr(os, "replace", None)
    if replace is not None:
        replace(tmp, path)
        return
    # MicroPython's rename overwrites on littlefs and FAT alike, but not on
    # every host, so clear the old file first when it refuses.
    try:
        os.rename(tmp, path)
    except OSError:
        os.remove(path)
        os.rename(tmp, path)


#: The device's registry, which the functions below use.
registry = Registry()

register = registry.register
unregister = registry.unregister
# No module-level providers(): the name is the endpointkit.providers package.
# Ask registry.providers() for the list.
poll = registry.poll
refresh = registry.refresh
pair = registry.pair
endpoints = registry.endpoints
find = registry.find
devices = registry.devices
find_device = registry.find_device
services = registry.services
enable = registry.enable
enabled = registry.enabled
forget = registry.forget
chosen = registry.chosen
pinned = registry.pinned
selection = registry.selection
selected = registry.selected
conflicts = registry.conflicts
select = registry.select
batch = registry.batch
pin = registry.pin
unpin = registry.unpin
subscribe = registry.subscribe
unsubscribe = registry.unsubscribe
set_store = registry.set_store
