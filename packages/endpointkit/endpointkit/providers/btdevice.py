# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Make the board a Bluetooth keyboard, mouse or gamepad to a computer or phone, from a picker.

Register once, and the board's Bluetooth keyboard, mouse and gamepad are
listed under ``keys.out``, ``pointer.out`` and ``gamepad.out``. Each endpoint
is the computer or phone at the other end, "Paired device over Bluetooth".
Choosing one starts the board as that device and calls the host it was last
connected to; a host that has paired with the board can also connect by
itself. `device` hands back the running ``btclassic.HIDDevice`` to type and
point with::

    import endpointkit
    from endpointkit.providers import btdevice

    btdevice.register()
    endpointkit.select("keys.out", "bt-device-keys-out:0")
    # pair the board from the computer, then:
    btdevice.device("keys.out").type("Hello from the board\\n")

Over Classic Bluetooth, keyboard and mouse share one device with media keys.
It keeps the same report descriptor whichever you choose first, and
`device` gives each chosen kind the same HIDDevice for typing, pointing or
sending a media key with ``consumer(usage)``. The device stops when both kinds
are let go. The gamepad and Bluetooth HID host each need their own HID role,
so switching to either asks before stopping the current one. The radio
stays on when the device stops.

Needs firmware with ``btclassic`` (an ESP32, or a Pico W or Pico 2 W).

**Over Bluetooth LE.** A board whose radio has no Classic Bluetooth (an S3,
C5 or C6) offers the same three endpoints over Bluetooth LE with
``bledev.hid``. The board is then one keyboard, mouse, media remote and
gamepad at once, whichever you chose, because a computer remembers a BLE
device by what it offered the first time. The host pairs with the board the
first time it connects, and the board keeps the keys. `device` hands back the
``bledev.hid.Peripheral``; drive its ``devices`` with ``adafruit_hid`` or
``bledev.hid_gamepad``::

    from adafruit_hid.keyboard import Keyboard
    from adafruit_hid.keyboard_layout_us import KeyboardLayoutUS

    btdevice.register()
    endpointkit.select("keys.out", "ble-device-keys-out:0")
    # pair the board from the computer, then:
    KeyboardLayoutUS(Keyboard(btdevice.device("keys.out").devices)).write("Hello\\n")

``bledev`` runs on asyncio. Where no event loop runs, as on an app's
screen, polling the registry runs the loop's ready tasks, and so does
`step`. These endpoints take the resource ``"ble.server"``: the board serves
one set of Bluetooth LE services at a time.

Bluetooth device choices start off after a restart by default. To restore
them, call `Registry.set_device_setting` with ``"bt:local"``,
``"keep_on_start"`` and ``True`` on the registry used to register them.
"""

import asyncio
import sys

import endpointkit
from endpointkit import device as devside

#: The ``btclassic.HIDDevice`` descriptor each kind starts with.
DESCRIPTORS = {"keys.out": "KEYBOARD", "pointer.out": "MOUSE", "gamepad.out": "GAMEPAD"}

#: What the endpoint is called: whichever host pairs with the board.
LABEL = "Paired device over Bluetooth"


class _ClassicHid:
    def __init__(self, descriptor, device=None):
        self._descriptor = descriptor
        self._device = device
        self._bt = None
        self._hid = None
        self._users = 0

    def _start(self, bt, make):
        if self._hid is None:
            bt = bt or self._bt
            if make is None or bt is None:
                import btclassic

                make = make or btclassic.HIDDevice
                # Listing the device never touches the radio.
                bt = bt or btclassic.Bluetooth()
            self._bt = bt
            hid = make(bt, getattr(make, self._descriptor))
            try:
                hid.connect()
            except OSError:
                pass  # a paired host can also connect by itself
            self._hid = hid
        self._users += 1
        return self._hid

    def _release(self):
        self._users -= 1
        if not self._users:
            hid, self._hid = self._hid, None
            hid.deinit()


class _HidDeviceProvider(endpointkit.Provider):
    remember = False
    _registry = None

    def keeps(self, local_id):
        return (local_id == "0" and self._registry is not None
                and self._registry.device_setting("bt:local", "keep_on_start") is True)


class BtDeviceProvider(_HidDeviceProvider):
    """The board as one kind of Bluetooth HID device.

    Args:
        kind (str): ``keys.out``, ``pointer.out`` or ``gamepad.out``.
        bt: the radio, a ``btclassic.Bluetooth``; made when the device is
            first chosen when None.
        hid (callable): makes the device, as ``btclassic.HIDDevice`` does
            (that when None).
    """

    resources = ("bt.hid",)

    def __init__(self, kind, bt, hid=None):
        devside.add(kind)
        endpointkit.Provider.__init__(self, kind, devside.provider_name("bt", kind))
        self.bt = bt
        self.make = hid
        self.hid = None
        self._shared = _ClassicHid(DESCRIPTORS[kind])
        self._seen = None

    def _connected(self):
        try:
            return self.hid is not None and bool(self.hid.connected)
        except OSError:
            return False

    def scan(self):
        self._seen = self._connected()
        state = endpointkit.CONNECTED if self._seen else endpointkit.AVAILABLE
        return [self.endpoint("0", LABEL, state, {"role": devside.ROLE}, device=self._shared._device)]

    def poll(self):
        if self._connected() == self._seen:
            return None
        return self.scan()

    def apply(self, endpoint, chosen):
        if not chosen:
            self.stop()
            return
        if self.hid is not None:
            return
        self.hid = self._shared._start(self.bt, self.make)
        self.bt = self._shared._bt
        self._seen = None

    def stop(self):
        if self.hid is not None:
            self.hid = None
            self._shared._release()


_bledev = None


def _step():
    """Run asyncio's ready tasks once, unless a loop already runs them: `bledev.step`,
    which every link that pumps shares, so their loops never nest."""
    global _bledev
    if _bledev is None:
        import bledev

        _bledev = bledev
    _bledev.step()


_ON_BOARD = sys.implementation.name in ("micropython", "circuitpython")


def _can_step():
    # A task can be made: on a board, where `step` runs it, or inside a running loop.
    return _ON_BOARD or _loop_running()


def _loop_running():
    try:
        if hasattr(asyncio, "get_running_loop"):
            asyncio.get_running_loop()
        else:
            asyncio.current_task()
        return True
    except RuntimeError:
        return False


class BleHid:
    """The one ``bledev.hid.Peripheral`` the three Bluetooth LE kinds share.

    It's made when the first kind is chosen and closed when the last lets
    go. While any is chosen and no host is connected, the board advertises.

    Args:
        ble: a bledev adapter; ``bledev.auto.adapter()`` with bonding on, when None.
        peripheral (callable): makes the device, as ``bledev.hid.Peripheral``
            does (that when None).
    """

    def __init__(self, ble=None, peripheral=None):
        self._ble = ble
        self.make = peripheral
        self.peripheral = None
        self.kinds = set()
        self._serving = None
        self._closing = None
        #: Why the last attempt to advertise failed, or None.
        self.error = None

    def ble(self):
        if self._ble is None:
            import bledev.auto

            self._ble = bledev.auto.adapter()
            # The host's keys are kept, so it reconnects without pairing again.
            bonding = getattr(self._ble, "enable_bonding", None)
            if bonding is not None:
                bonding()
        return self._ble

    def connected(self):
        p = self.peripheral
        if p is None or p.connection is None:
            return False
        try:
            return bool(p.connection.is_connected())
        except OSError:
            return False

    def start(self, kind):
        repl = sys.modules.get("bledev.repl")
        if repl is not None and repl.is_running():
            raise OSError("Bluetooth LE is serving the REPL and files; turn that off first")
        self.kinds.add(kind)
        if self.peripheral is None:
            make = self.make
            if make is None:
                from bledev.hid import Peripheral as make
            # Always the whole set, so a computer that paired for one kind
            # finds the others there too.
            self.peripheral = make(self.ble(), keyboard=True, mouse=True, consumer=True, gamepad=True,
                                   encrypted=True)
        self.step()

    def release(self, kind):
        self.kinds.discard(kind)
        if not self.kinds:
            self.close()

    def step(self):
        """Advertise again if no host is connected, and run asyncio's ready tasks once."""
        p = self.peripheral
        if p is not None and _can_step() and not self.connected():
            task = self._serving
            if task is None or task.done():
                self._serving = asyncio.create_task(self._serve(p))
        self._run()

    async def _serve(self, p):
        try:
            await p.serve()
            self.error = None
        except Exception as exc:  # noqa: BLE001 - kept for the picker; the next step tries again
            self.error = str(exc) or exc.__class__.__name__

    def _run(self):
        if _ON_BOARD:
            _step()

    def close(self):
        p, self.peripheral = self.peripheral, None
        task, self._serving = self._serving, None
        if task is not None and not task.done():
            task.cancel()  # stops advertising
        if p is None:
            return
        p.close()
        conn = p.connection
        if conn is not None and conn.is_connected() and _can_step():
            self._closing = asyncio.create_task(conn.disconnect())
        self._run()


class BleDeviceProvider(_HidDeviceProvider):
    """The board as one kind of Bluetooth LE HID device, sharing a `BleHid`.

    Args:
        kind (str): ``keys.out``, ``pointer.out`` or ``gamepad.out``.
        hid (BleHid): the peripheral the three kinds share.
    """

    resources = ("ble.server",)

    def __init__(self, kind, hid):
        devside.add(kind)
        endpointkit.Provider.__init__(self, kind, devside.provider_name("ble", kind))
        self.shared = hid
        self.chosen = False
        self._seen = None

    @property
    def hid(self):
        return self.shared.peripheral if self.chosen else None

    def _connected(self):
        return self.chosen and self.shared.connected()

    def scan(self):
        self._seen = self._connected()
        state = endpointkit.CONNECTED if self._seen else endpointkit.AVAILABLE
        return [self.endpoint("0", LABEL, state, {"role": devside.ROLE}, device="ble-hid")]

    def poll(self):
        if self.chosen:
            self.shared.step()
        if self._connected() == self._seen:
            return None
        return self.scan()

    def apply(self, endpoint, chosen):
        if not chosen:
            self.stop()
            return
        self.chosen = True
        self.shared.start(self.kind)
        self._seen = None

    def stop(self):
        if self.chosen:
            self.chosen = False
            self.shared.release(self.kind)


_providers = {}
_shared = None


def ble_possible():
    """True when this board can be a Bluetooth LE keyboard, mouse and gamepad.

    It imports the firmware's Bluetooth module and starts nothing. A computer
    or a browser can't advertise, so it's False there.
    """
    if sys.implementation.name not in ("micropython", "circuitpython"):
        return False
    if sys.platform in ("webassembly", "emscripten"):
        return False
    for name in ("bluetooth", "_bleio"):
        try:
            __import__(name)
        except ImportError:
            continue
        try:
            import bledev.hid  # noqa: F401
        except ImportError:
            return False
        return True
    return False


def _classic_possible():
    try:
        import btclassic
    except ImportError:
        return False
    return hasattr(btclassic, "HIDDevice")


def register(registry=None, bt=None, hid=None, ble=None, peripheral=None):
    """Register the board's Bluetooth keyboard, mouse and gamepad.

    With Classic Bluetooth (``btclassic.HIDDevice``) the keyboard and mouse
    share a device with media keys. Without Classic Bluetooth, the kinds
    share a Bluetooth LE device (``bledev.hid``) when available. Registering
    again returns the providers already registered.

    Args:
        registry (endpointkit.Registry): where to register; endpointkit's own when None.
        bt: the radio, a ``btclassic.Bluetooth``; made when a device is
            first chosen when None, so registering never touches it.
        hid (callable): stands in for ``btclassic.HIDDevice``.
        ble: the bledev adapter for Bluetooth LE; made when a device is
            first chosen when None.
        peripheral (callable): stands in for ``bledev.hid.Peripheral``, and
            registers the Bluetooth LE providers.

    Returns:
        list: the three providers.

    Raises:
        ImportError: the board has neither Classic Bluetooth with HIDDevice
            nor Bluetooth LE with ``bledev``.
    """
    global _shared
    if not _providers:
        registry = registry or endpointkit.registry
        use_ble = peripheral is not None or (hid is None and not _classic_possible())
        if use_ble:
            if peripheral is None and not ble_possible():
                raise ImportError("no btclassic HIDDevice, and no Bluetooth LE with bledev")
            _shared = BleHid(ble, peripheral)
        else:
            combo = _ClassicHid("COMBO", "bt-hid")
        for kind in ("keys.out", "pointer.out", "gamepad.out"):
            if use_ble:
                provider = BleDeviceProvider(kind, _shared)
            else:
                provider = BtDeviceProvider(kind, bt, hid)
                if kind != "gamepad.out":
                    provider._shared = combo
            provider._registry = registry
            _providers[kind] = registry.register(provider)
    return [_providers[k] for k in ("keys.out", "pointer.out", "gamepad.out")]


def device(kind):
    """The running device chosen under *kind*, or None.

    A ``btclassic.HIDDevice`` over Classic Bluetooth, shared by keyboard and
    mouse, or a ``bledev.hid.Peripheral`` over Bluetooth LE, shared by all three.
    """
    provider = _providers.get(kind)
    return provider.hid if provider is not None else None


def step():
    """Run Bluetooth LE's ready tasks once, and advertise again if the host left.

    Polling the registry does this; call it from a loop that sends a lot
    between polls. It does nothing over Classic Bluetooth.
    """
    if _shared is not None:
        _shared.step()


def ble_in_use():
    """True while the board is a Bluetooth LE keyboard, mouse or gamepad.

    Those hold the board's Bluetooth LE services, so another server (the
    REPL over Bluetooth, Improv Wi-Fi setup) has to wait for them to be let go.
    """
    return _shared is not None and bool(_shared.kinds)
