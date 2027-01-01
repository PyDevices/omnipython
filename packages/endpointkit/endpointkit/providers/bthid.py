# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Bluetooth keyboards, mice and gamepads, as endpointkit endpoints.

Register once, and the Bluetooth keyboards, mice and gamepads a scan finds
are listed under ``keys``, ``pointer`` and ``gamepad``, beside the USB ones::

    import endpointkit
    from endpointkit.providers import bthid

    bthid.register()
    endpointkit.refresh("keys")         # turns the radio on and looks
    # ... endpointkit.poll() until the keyboard is listed, "needs pairing" ...
    endpointkit.pair("bt-keys:a1b2c3d4e5f6")
    endpointkit.select("keys", "bt-keys:a1b2c3d4e5f6")
    while True:
        endpointkit.poll()              # applibs.app's Shell does this for you
        for event in bthid.read("keys"):
            print(event)                # inputevents.Key, as a USB keyboard gives

A board with Bluetooth Classic (an ESP32 or an ESP32-S31, on firmware with
btclassic) lists Classic devices under ``bt-keys``, ``bt-pointer`` and
``bt-gamepad``; one with Bluetooth LE (those, an ESP32-S3, C3, C6 and the
rest, on MicroPython or CircuitPython) lists BLE ones under ``ble-keys``,
``ble-pointer`` and ``ble-gamepad``. A device is listed under the kinds its
Class of Device or its advertised appearance names, and once it has
connected, under the kinds its report descriptor names. One that doesn't
say what it is is listed under all three until then.

A device found by a scan needs pairing. Pairing connects to it, and once
it's paired it is listed until the board forgets it. Choosing it connects to
it, and it stays chosen: after a restart, or when it wakes from sleep, it
connects again. Its reports are read as the same ``inputevents`` records a USB
keyboard, mouse or joystick gives, through `read`, and a gamepad's state is
in `pad`.

Nothing touches the radio until something asks for a scan (a picker's Scan
button, or ``endpointkit.refresh``) or a device is chosen. Registering lists
the devices paired before, which it keeps in a file when `register` is given
one.

A board holds one Bluetooth Classic HID device at a time, so every Classic
endpoint takes the resource ``"bt.hid"``, and choosing a second device asks
to stop the first. A keyboard with a touchpad is one device listed under two
kinds, so it can be chosen under both. BLE endpoints take no resource: a
board connects to several BLE devices at once.

On a computer the operating system pairs Bluetooth keyboards, mice and
gamepads itself and keeps their reports from programs: they arrive as the
computer's own keyboard, mouse and gamepads, which ``displaydev.endpoints``
lists. `register` registers nothing there.
"""

import boarddev

import sys

import endpointkit
from endpointkit.hid import KINDS, appearance_kinds, class_kinds, report_kinds

try:
    import json
except ImportError:  # a CircuitPython build without json
    json = None

try:
    import inputevents
except ImportError:  # registering and listing work without it; reading needs it
    inputevents = None

#: How long a Bluetooth Classic scan looks, in milliseconds (1280 to 61440, in steps of 1280).
INQUIRY_MS = 10240
#: How long a Bluetooth LE scan looks, in milliseconds.
SCAN_MS = 10000
#: How long a call to a Bluetooth Classic device may take to connect, in milliseconds.
CALL_MS = 20000
#: How long a Bluetooth LE connection may take to come up, in milliseconds.
CONNECT_MS = 10000
#: How often a chosen Bluetooth LE device that isn't connected is called again, in milliseconds.
RECONNECT_MS = 5000
#: The most events kept for each kind between two `read` calls; the oldest go first.
QUEUE = 64

_BROWSER = sys.platform in ("webassembly", "emscripten")

try:
    from time import ticks_diff, ticks_ms
except ImportError:  # CPython
    from time import monotonic as _monotonic

    def ticks_ms():
        return int(_monotonic() * 1000)

    def ticks_diff(a, b):
        return a - b


def _hex(addr):
    return "".join("%02x" % b for b in addr)


def _colons(hexaddr):
    return ":".join(hexaddr[i:i + 2] for i in range(0, len(hexaddr), 2))


def _kind_of(event):
    """The kind an event read from a device belongs to."""
    t = event.type
    if t == inputevents.KEYDOWN or t == inputevents.KEYUP:
        return "keys"
    if t in (inputevents.MOUSEMOTION, inputevents.MOUSEBUTTONDOWN, inputevents.MOUSEBUTTONUP, inputevents.MOUSEWHEEL):
        return "pointer"
    return "gamepad"


class Pad:
    """What a gamepad holds now: its `buttons` (numbers held, from 1), its
    `axes` (axis usage, ``0x010030`` for X, to -1.0 to 1.0) and its `hats`
    (hat number to 0 for up, clockwise to 7 for up-left, or -1 centred).

    ``layout`` is ``(buttons, axes, hats)``: every button number, every axis
    usage and how many hats the report descriptor has. ``inputevents`` counts the
    reports that changed anything.
    """

    # A hat's (x, y), y up, as a direction: 0 up, clockwise to 7 up-left.
    _DIRECTIONS = {(0, 1): 0, (1, 1): 1, (1, 0): 2, (1, -1): 3, (0, -1): 4, (-1, -1): 5, (-1, 0): 6, (-1, 1): 7}

    def __init__(self, name, decoder):
        self.name = name
        usages = getattr(decoder, "axis_usages", None) or [0x010030 + i for i in range(decoder.num_axes)]
        self.layout = (tuple(range(1, decoder.num_buttons + 1)), tuple(usages), decoder.num_hats)
        self.buttons = set()
        self.axes = {}
        self.hats = {}
        self.events = 0
        self._usages = usages

    def feed(self, event):
        t = event.type
        if t == inputevents.JOYBUTTONDOWN:
            self.buttons.add(event.button + 1)
        elif t == inputevents.JOYBUTTONUP:
            self.buttons.discard(event.button + 1)
        elif t == inputevents.JOYAXISMOTION:
            usage = self._usages[event.axis] if event.axis < len(self._usages) else 0x010030 + event.axis
            self.axes[usage] = event.value
        elif t == inputevents.JOYHATMOTION:
            self.hats[event.hat] = self._DIRECTIONS.get(tuple(event.value), -1)
        else:
            return
        self.events += 1


class _Device:
    """One keyboard, mouse or gamepad a link knows."""

    def __init__(self, key, name, kinds, paired=False):
        self.key = key            # the endpoint's local id: the address in hex
        self.name = name
        self.kinds = list(kinds)
        self.paired = paired
        self.described = False    # its kinds came from its report descriptor
        self.native = None        # a link's own record of it (a bledev Device)
        self.addr_type = 0

    def label(self):
        return self.name or "Bluetooth device " + _colons(self.key)


class Link:
    """One Bluetooth transport's devices, shared by its three providers.

    A subclass finds devices (`look`), connects to them (`connect`), and
    hands what they send to `_deliver`. `providers` makes the providers.

    Args:
        prefix (str): the providers' names are this, a dash and the kind.
        resources (tuple): the resources each endpoint takes.
        store (str or None): a JSON file the paired devices are kept in.
    """

    prefix = None
    resources = ()
    _can_discover = False

    def __init__(self, store=None):
        self.store = store
        self.devices = {}         # local id -> _Device, in the order found
        self.order = []
        self.chosen = {}          # kind -> [local id]
        self.queues = {}          # kind -> [event]
        self.pads = {}            # local id -> Pad
        self.generation = 0
        self._load()

    # -- what the providers ask ----------------------------------------------------

    def providers(self):
        """One `HIDProvider` for each of ``keys``, ``pointer`` and ``gamepad``."""
        made = []
        for kind in KINDS:
            made.append(HIDProvider(self, kind, leader=not made))
        return made

    def endpoints(self, provider):
        found = []
        for key in self.order:
            dev = self.devices[key]
            if provider.kind not in dev.kinds:
                continue
            if self.connected(key):
                state = endpointkit.CONNECTED
            elif dev.paired or self.connecting(key):
                state = endpointkit.AVAILABLE
            else:
                state = endpointkit.NEEDS_PAIRING
            found.append(provider.endpoint(key, dev.label(), state, caps={"address": _colons(key)}, device=self.prefix + ":" + key))
        return found

    def is_chosen(self, key, kind=None):
        if kind is not None:
            return key in self.chosen.get(kind, ())
        return any(key in ids for ids in self.chosen.values())

    def choose(self, key, kind, chosen):
        ids = self.chosen.setdefault(kind, [])
        if chosen:
            if key not in ids:
                ids.append(key)
            if not self.connected(key) and not self.connecting(key):
                self.connect(key)
        else:
            if key in ids:
                ids.remove(key)
            self.queues.pop(kind, None)
            if not self.is_chosen(key):
                self.disconnect(key)
        self.generation += 1

    # -- for a subclass -------------------------------------------------------------

    def look(self):
        """Start looking for devices; what's found is reported by `update`."""

    def update(self):
        """Take in what the radio found and what connected; True when anything changed."""
        return False

    def connect(self, key):
        """Connect to (and pair with) the device *key*, without waiting."""

    def disconnect(self, key):
        """Let the device *key* go."""

    def connected(self, key):
        return False

    def connecting(self, key):
        return False

    def pump(self):
        """Read what the connected devices sent, into `_deliver`."""

    def stop(self):
        """Let every device go."""

    def learn(self, key, name, kinds, paired=False):
        """Add a device a scan or a connection found, or update one known;
        True when anything changed."""
        dev = self.devices.get(key)
        if dev is None:
            if not kinds:
                return False
            dev = _Device(key, name, kinds, paired)
            self.devices[key] = dev
            self.order.append(key)
            return True
        changed = False
        if name and dev.name != name:
            dev.name = name
            changed = True
        if kinds and not dev.described and sorted(kinds) != sorted(dev.kinds):
            dev.kinds = list(kinds)
            changed = True
        if paired and not dev.paired:
            dev.paired = True
            changed = True
        return changed

    def described(self, key, descriptor):
        """The device *key* connected and gave its report descriptor: list
        it under the kinds that names, and keep it as paired."""
        dev = self.devices.get(key)
        if dev is None:
            return
        kinds = report_kinds(descriptor) if descriptor else []
        if kinds and (sorted(kinds) != sorted(dev.kinds) or not dev.described):
            dev.kinds = kinds
        dev.described = bool(kinds)
        dev.paired = True
        self._save()

    def make_pad(self, key, decoder):
        dev = self.devices.get(key)
        if dev is not None and "gamepad" in dev.kinds and decoder.num_axes + decoder.num_buttons:
            self.pads[key] = Pad(dev.label(), decoder)

    def _deliver(self, key, event):
        kind = _kind_of(event)
        if kind == "gamepad":
            pad = self.pads.get(key)
            if pad is not None:
                pad.feed(event)
        if not self.is_chosen(key, kind):
            return
        queue = self.queues.setdefault(kind, [])
        if len(queue) >= QUEUE:
            queue.pop(0)
        queue.append(event)

    # -- the file -------------------------------------------------------------------

    def _load(self):
        if not self.store or json is None:
            return
        try:
            with open(self.store) as f:
                kept = json.load(f)
        except OSError:
            return
        except ValueError as exc:
            boarddev.log("endpointkit.providers.bthid", "%s isn't JSON. Starting with no paired devices." % self.store, exc)
            return
        for row in kept.get(self.prefix, ()) if isinstance(kept, dict) else ():
            try:
                key, name, kinds = row[0], row[1], row[2]
            except (IndexError, TypeError):
                continue
            if key in self.devices or not kinds:
                continue
            dev = _Device(key, name, [k for k in kinds if k in KINDS], paired=True)
            dev.described = True
            dev.addr_type = row[3] if len(row) > 3 else 0
            self.devices[key] = dev
            self.order.append(key)

    def _save(self):
        if not self.store or json is None:
            return
        try:
            with open(self.store) as f:
                kept = json.load(f)
            if not isinstance(kept, dict):
                kept = {}
        except (OSError, ValueError):
            kept = {}
        kept[self.prefix] = [[d.key, d.name, d.kinds, d.addr_type]
                             for d in (self.devices[k] for k in self.order) if d.paired and d.described]
        try:
            with open(self.store, "w") as f:
                json.dump(kept, f)
        except OSError as exc:  # no room, or a read-only filesystem: kept until the restart
            boarddev.log("endpointkit.providers.bthid", "The paired devices can't be saved.", exc)


class HIDProvider(endpointkit.Provider):
    """One kind of what a `Link` knows.

    Only the first of a link's providers (the *leader*) asks the link for
    news and controls discovery; the registry polls providers in the order
    they registered, so the other two see the same results.
    """

    role = endpointkit.USE

    def __init__(self, link, kind, leader=False):
        endpointkit.Provider.__init__(self, kind, "%s-%s" % (link.prefix, kind), link.resources)
        self.link = link
        self.leader = leader
        self.transport = link.prefix
        self.pairs = leader and link._can_discover
        self._scans = 0
        self._quiet = False
        self._generation = -1

    def scan(self):
        # The first scan is the one register() makes: it lists what's known
        # and leaves the radio alone. So is the one the registry makes right
        # after pair(), which mustn't start a scan while the link comes up.
        self._scans += 1
        if self._scans > 1 and not self._quiet:
            self.link.look()
        self._quiet = False
        return self._endpoints()

    def poll(self):
        if self.leader and self.link.update():
            self.link.generation += 1
        if self.link.generation == self._generation:
            return None
        return self._endpoints()

    def discover(self, on):
        """Start or stop the scan shared by this transport's HID providers."""
        if self.pairs:
            if on:
                self.link.look()
            else:
                self.link._stop_scan()

    def _endpoints(self):
        self._generation = self.link.generation
        return self.link.endpoints(self)

    def pair(self, endpoint, secret=None):
        key = endpoint.local_id
        try:
            if self.link._can_discover:
                self.link._stop_scan()
            self.link.connect(key)
        except (OSError, ValueError) as exc:
            raise ValueError("%s can't pair: %s" % (endpoint.label, exc))
        self.link.generation += 1
        self._quiet = True

    def apply(self, endpoint, chosen):
        self.link.choose(endpoint.local_id, self.kind, chosen)
        if not chosen:
            dev = self.link.devices.get(endpoint.local_id)
            endpoint.state = endpointkit.AVAILABLE if dev is not None and dev.paired else endpointkit.NEEDS_PAIRING

    def forget(self, local_id):
        """Drop a remembered HID device from the shared link and its store."""
        link = self.link
        if local_id not in link.devices:
            return  # the same device can have endpoints under several kinds
        if link.connected(local_id) or link.connecting(local_id):
            link.disconnect(local_id)
        for kind, ids in link.chosen.items():
            if local_id in ids:
                ids.remove(local_id)
                link.queues.pop(kind, None)
        link.pads.pop(local_id, None)
        del link.devices[local_id]
        link.order.remove(local_id)
        link._save()
        link.generation += 1

    def stop(self):
        if self.leader:
            self.link.stop()


# -- Bluetooth Classic ------------------------------------------------------------


class ClassicLink(Link):
    """Bluetooth Classic keyboards, mice and gamepads, through ``btclassic.HIDHost``.

    A board holds one at a time.

    Args:
        module: what stands for ``btclassic``; btclassic itself when None.
        store (str or None): a JSON file the paired devices are kept in.
        inquiry_ms (int): how long a scan looks.
    """

    prefix = "bt"
    resources = ("bt.hid",)
    _can_discover = True

    def __init__(self, module=None, store=None, inquiry_ms=INQUIRY_MS):
        if module is None:
            import btclassic as module
        self.bc = module
        self.inquiry_ms = inquiry_ms
        self.bt = None
        self.host = None
        self.peer = None          # the local id of the device connected now
        self.decoder = None
        self.want = None          # the local id being called
        self._called = 0
        self._looking = False
        Link.__init__(self, store)

    def _radio(self):
        if self.bt is None:
            self.bt = self.bc.Bluetooth()
        if not self.bt.active():
            self.bt.active(True)
        return self.bt

    def _host(self):
        if self.host is None:
            self.host = self.bc.HIDHost(self._radio())
        return self.host

    def look(self):
        if not self._looking:
            self._radio().inquiry(self.inquiry_ms)
            self._looking = True

    def _stop_scan(self):
        if self._looking:
            self.bt.inquiry(0)
            self._looking = False

    def update(self):
        changed = False
        if self._looking and self.bt is not None:
            for addr, name, cod, _rssi in self.bt.found():
                changed = self.learn(_hex(addr), name, class_kinds(cod)) or changed
            self._looking = self.bt.inquiring()
        host = self.host
        if host is None:
            return changed
        peer = _hex(host.peer) if host.connected and host.peer else None
        if peer != self.peer:
            self.peer = peer
            self.decoder = None
            changed = True
            if peer is not None:
                if peer == self.want:
                    self.want = None
                if peer not in self.devices:
                    # A device paired before that called the board itself.
                    self.learn(peer, None, list(KINDS))
                self.described(peer, host.descriptor)
                self._decoder(peer, host.descriptor)
        if self.want is not None and ticks_diff(ticks_ms(), self._called) > CALL_MS:
            # The call went unanswered: the device is away, asleep or refused.
            self.want = None
            changed = True
        return changed

    def _decoder(self, key, descriptor):
        if not descriptor:
            return
        from bledev.hidreport import Decoder, HIDParseError, ReportMap

        try:
            self.decoder = Decoder(ReportMap(descriptor))
        except HIDParseError as exc:
            boarddev.log("endpointkit.providers.bthid", "The report descriptor for %s doesn't parse." % key, exc)
            return
        self.make_pad(key, self.decoder)

    def connect(self, key):
        host = self._host()
        if self.peer is not None and self.peer != key:
            host.disconnect()
        self._stop_scan()    # a scan slows the call down
        host.connect(bytes.fromhex(key))
        self.want = key
        self._called = ticks_ms()

    def disconnect(self, key):
        if self.want == key:
            self.want = None
        if self.host is not None and (self.peer == key or self.peer is None):
            self.host.disconnect()

    def connected(self, key):
        return self.peer == key

    def connecting(self, key):
        return self.want == key

    def pump(self):
        host, decoder, peer = self.host, self.decoder, self.peer
        if host is None or peer is None:
            return
        while True:
            report = host.read()
            if not report:
                return
            if decoder is None:
                continue
            for event in decoder.feed(report):
                self._deliver(peer, event)

    def stop(self):
        self._stop_scan()
        if self.host is not None:
            self.host.deinit()
            self.host = None
        self.peer = self.want = self.decoder = None


# -- Bluetooth LE -------------------------------------------------------------------


_bledev = None


def _step():
    """Run asyncio's ready tasks once, unless a loop already runs them: `bledev.step`,
    which every link that pumps shares, so their loops never nest."""
    global _bledev
    if _bledev is None:
        import bledev

        # A timer can poll the registry while another module imports bledev.
        if not hasattr(bledev, "step"):
            return
        _bledev = bledev
    _bledev.step()


class BleLink(Link):
    """Bluetooth LE keyboards, mice and gamepads, through ``bledev.hid``.

    bledev runs on asyncio, and an app's screen runs no event loop, so each
    `update` and `pump` runs the loop's ready tasks once.

    Args:
        ble: a bledev adapter; ``bledev.auto.adapter()`` when None.
        store (str or None): a JSON file the paired devices are kept in.
        scan_ms (int): how long a scan looks.
    """

    prefix = "ble"

    def __init__(self, ble=None, store=None, scan_ms=SCAN_MS):
        import asyncio

        self.asyncio = asyncio
        self._ble = ble
        self._can_discover = not _BROWSER and (
            ble is None or (ble.backend != "webble" and ble.capabilities()["central"])
        )
        self.scan_ms = scan_ms
        self.hosts = {}           # local id -> bledev.hid.Host
        self.tasks = {}           # local id -> the task connecting to it
        self.tried = {}           # local id -> when a call last ended without a link
        self.errors = {}          # local id -> why the last call failed
        self._scan = None
        self._found = []
        Link.__init__(self, store)

    def ble(self):
        if self._ble is None:
            import bledev.auto

            self._ble = bledev.auto.adapter()
            # A keyboard that pairs keeps its keys, so it reconnects without pairing again.
            bonding = getattr(self._ble, "enable_bonding", None)
            if bonding is not None:
                bonding()
        return self._ble

    def _start(self, coro):
        return self.asyncio.create_task(coro)

    def step(self):
        """Run the loop's ready tasks once, where nothing else runs them."""
        if sys.implementation.name not in ("micropython", "circuitpython") or _BROWSER:
            return
        # A display timer that polls the registry can fire inside a step or
        # inside another link's task: bledev's step does nothing there.
        _step()

    def look(self):
        if self._scan is None or self._scan.done():
            self._scan = self._start(self._look())

    def _stop_scan(self):
        task, self._scan = self._scan, None
        if task is not None and not task.done():
            task.cancel()

    async def _look(self):
        from bledev import UUID

        hid = UUID(0x1812)
        try:
            async with self.ble().scan(self.scan_ms, active=True) as scanner:
                async for result in scanner:
                    services = result.services()
                    appearance = result.appearance or 0
                    if hid not in services and appearance >> 6 != 0x0F:
                        continue
                    kinds = appearance_kinds(appearance)
                    if kinds:
                        self._found.append((result.device, result.name(), kinds))
        except Exception as exc:  # noqa: BLE001 - a scan that fails is said, and the next one tries again
            boarddev.log("endpointkit.providers.bthid", "The Bluetooth LE scan failed.", exc)

    def _key(self, device):
        addr = device.addr
        return _hex(addr) if addr else device.address.replace(":", "").lower()

    def update(self):
        self.step()
        changed = False
        found, self._found = self._found, []
        for device, name, kinds in found:
            key = self._key(device)
            if self.learn(key, name, kinds):
                changed = True
            dev = self.devices.get(key)
            if dev is not None:
                dev.native = device
                dev.addr_type = device.addr_type
        for key in list(self.hosts):
            host = self.hosts[key]
            if not host.connection.is_connected():
                del self.hosts[key]
                self.tried[key] = ticks_ms()
                changed = True
        for key in list(self.tasks):
            if self.tasks[key].done():
                del self.tasks[key]
                if key not in self.hosts:
                    self.tried[key] = ticks_ms()
                changed = True
        # A chosen device that went away is called again until it's back.
        now = ticks_ms()
        for key in self.order:
            if key in self.hosts or key in self.tasks or not self.is_chosen(key):
                continue
            if ticks_diff(now, self.tried.get(key, now - RECONNECT_MS)) >= RECONNECT_MS:
                self.connect(key)
        return changed

    def connect(self, key):
        if key in self.tasks or key in self.hosts:
            return
        dev = self.devices.get(key)
        if dev is None:
            raise ValueError("no device %s is known" % _colons(key))
        self.tasks[key] = self._start(self._connect(key, dev))

    async def _connect(self, key, dev):
        import bledev
        import bledev.hid

        ble = self.ble()
        device = dev.native
        if device is None:
            device = bledev.Device(ble, bytes.fromhex(key), dev.addr_type, name=dev.name)
        try:
            host = await bledev.hid.connect(ble, device=device, timeout_ms=CONNECT_MS)
        except Exception as exc:  # noqa: BLE001 - away, asleep or refused: said, and called again if chosen
            self.errors[key] = str(exc) or exc.__class__.__name__
            return
        self.errors.pop(key, None)
        self.hosts[key] = host
        self.described(key, host.report_map.descriptor)
        self.make_pad(key, host.decoder)

    def disconnect(self, key):
        task = self.tasks.pop(key, None)
        if task is not None:
            task.cancel()
        host = self.hosts.pop(key, None)
        if host is not None:
            self._start(host.close())

    def connected(self, key):
        return key in self.hosts

    def connecting(self, key):
        return key in self.tasks

    def pump(self):
        self.step()
        for key in list(self.hosts):
            try:
                found = self.hosts[key].poll()
            except Exception:  # noqa: BLE001 - the link dropped; update() finds it gone
                continue
            for event in found:
                self._deliver(key, event)

    def stop(self):
        self._stop_scan()
        for key in list(self.tasks):
            self.tasks.pop(key).cancel()
        for key in list(self.hosts):
            self._start(self.hosts.pop(key).close())
        self.step()


# -- the module's own links ---------------------------------------------------------

_links = []
_providers = []


def classic_available():
    """Whether this firmware can host Bluetooth Classic keyboards: btclassic with ``HIDHost``."""
    try:
        import btclassic
    except ImportError:
        return False
    return hasattr(btclassic, "HIDHost")


def ble_available():
    """Whether this board can host Bluetooth LE keyboards: MicroPython's
    ``bluetooth`` or CircuitPython's ``_bleio``. A computer or a browser
    can't: their operating system or browser keeps HID devices to itself."""
    if sys.implementation.name not in ("micropython", "circuitpython") or _BROWSER:
        return False
    for name in ("bluetooth", "_bleio"):
        try:
            __import__(name)
            return True
        except ImportError:
            pass
    return False


def register(registry=None, store=None, classic=None, ble=None):
    """Register the providers this board can have, once; returns them.

    Args:
        registry (endpointkit.Registry): where to register; endpointkit's own
            when None.
        store (str or None): a JSON file the paired devices are kept in, so
            they're listed after a restart.
        classic: a `ClassicLink` to use, or False for none; one made here
            when None and `classic_available`.
        ble: a `BleLink` to use, or False for none; one made here when None
            and `ble_available`.

    Raises:
        OSError: this board can host neither.
    """
    if _providers:
        return list(_providers)
    if classic is None:
        classic = ClassicLink(store=store) if classic_available() else False
    if ble is None:
        ble = BleLink(store=store) if ble_available() else False
    links = [link for link in (classic, ble) if link]
    if not links:
        raise OSError("this board can't host Bluetooth keyboards: no btclassic HIDHost and no Bluetooth LE")
    reg = registry if registry is not None else endpointkit.registry
    for link in links:
        for provider in link.providers():
            reg.register(provider)
            _providers.append(provider)
        _links.append(link)
    return list(_providers)


def unregister(registry=None):
    """Remove the providers `register` made, letting every device go."""
    reg = registry if registry is not None else endpointkit.registry
    for provider in _providers:
        reg.unregister(provider)
    _providers[:] = []
    _links[:] = []


def registered():
    """Whether `register` has registered any providers."""
    return bool(_providers)


def links():
    """The links `register` made: a `ClassicLink`, a `BleLink`, or both."""
    return list(_links)


def read(kind):
    """The ``inputevents`` records the chosen devices of *kind* sent since the
    last call, oldest first: ``inputevents.Key`` for ``keycodes``, ``Motion``,
    ``Button`` and ``Wheel`` for ``pointer``, and ``JoyAxisMotion``,
    ``JoyHatMotion`` and ``JoyButtonDown``/``Up`` for ``gamepad``.

    Call it often (every 20 ms for typing): it reads the radio too.
    """
    out = []
    for link in _links:
        link.pump()
        queue = link.queues.get(kind)
        if queue:
            out.extend(queue)
            del queue[:]
    return out


def pad(endpoint=None):
    """A chosen gamepad's `Pad`: *endpoint*'s, or the first chosen one that
    is connected; None while there's none. Reads the radio first."""
    for link in _links:
        link.pump()
        if endpoint is not None:
            if endpoint.provider.link is link and link.connected(endpoint.local_id):
                return link.pads.get(endpoint.local_id)
            continue
        for key in link.chosen.get("gamepad", ()):
            if link.connected(key) and key in link.pads:
                return link.pads[key]
    return None
