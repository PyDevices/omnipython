# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Pick what a CircuitPython board offers its USB host, to take effect at the next reset.

`usbdev.device.endpoints` starts USB functions while the board runs.
CircuitPython can't: it fixes its USB port before your program starts, so a
tick here is a request that `usbdev.device.cpboot` writes into ``boot.py``.
Register once, as you would there, and the same ``keys.out``, ``pointer.out``,
``gamepad.out`` and ``storage.out`` endpoints appear under the board's
**USB port** (``usb:local``)::

    from usbdev.device import cpusb

    cpusb.register()

An endpoint whose tick and running state differ carries ``caps["reset"]``
True: the host sees the change after a reset. The keyboard, mouse and gamepad
ticks compare with ``usb_hid.devices``; the drive tick is the request itself,
since CircuitPython can't say whether it's on. The first time, the ticks are
what CircuitPython started with, so nothing differs until you change one.

Where ``boot.py`` can't be written, every endpoint is unavailable and its
``caps["why"]`` says how to let the board write it. If the block in
``boot.py`` failed at the last start, ``caps["why"]`` says why, and USB stayed
as CircuitPython sets it.
"""

import os

import endpointkit
from endpointkit import device as devside

from . import cpboot

try:
    import usb_hid
except ImportError:
    usb_hid = None

try:
    import supervisor
except ImportError:
    supervisor = None

_LOCAL_DEVICE = "usb:local"
_ROLES_SET = "roles_set"

#: The usage page and usage of the HID device each kind serves.
_USAGE = {"keys.out": (0x01, 0x06), "pointer.out": (0x01, 0x02), "gamepad.out": (0x01, 0x05)}

_seeding = False


def _running(kind):
    """True when ``usb_hid`` has the device *kind* serves, as it started."""
    for device in usb_hid.devices or ():
        if (device.usage_page, device.usage) == _USAGE[kind]:
            return True
    return False


def _host_connected():
    return supervisor is not None and supervisor.runtime.usb_connected


def _why():
    """Why the roles can't be saved, or the last start's block failed: a sentence, or None."""
    if not cpboot.writable():
        return cpboot._READ_ONLY
    try:
        with open(cpboot._ERROR_FILE) as f:
            return "USB set-up in boot.py failed: " + f.read()
    except OSError:
        return None


class _Role(endpointkit.Provider):
    """One kind's endpoints; the subclass says what's running."""

    transport = "usb"
    role = endpointkit.OFFER

    def __init__(self, kind):
        devside.add(kind)
        endpointkit.Provider.__init__(self, kind, devside.provider_name("usb", kind))
        self.registry = None
        self.peers = []
        self.on = False
        self._shown = None

    def running(self):
        """Whether the role is on at this start, or None when the board can't say."""
        raise NotImplementedError

    def tick_id(self):
        """The endpoint whose choice means the role is on."""
        return self.name + ":0"

    def scan(self):
        why = _why()
        self._shown = self._signature()
        state = endpointkit.AVAILABLE if cpboot.writable() else endpointkit.UNAVAILABLE
        running = self.running()
        if state == endpointkit.AVAILABLE and self.on and running is not False and _host_connected():
            state = endpointkit.CONNECTED
        caps = {"role": devside.ROLE, "device_name": "USB port",
                "reset": running is not None and running != self.on}
        if why is not None:
            caps["why"] = why
        return self._endpoints(state, caps)

    def _endpoints(self, state, caps):
        return [self.endpoint("0", devside.USB_LABEL, state, caps, device=_LOCAL_DEVICE)]

    def _signature(self):
        return (self.on, self.running(), _host_connected(), cpboot.writable())

    def poll(self):
        self._seed()
        if self._shown == self._signature():
            return None
        return self.scan()

    def apply(self, endpoint, chosen):
        self.on = chosen if endpoint.id == self.tick_id() else not chosen
        if not _seeding:
            cpboot.install()
        running = self.running()
        endpoint.caps["reset"] = running is not None and running != self.on
        self._shown = None

    def _seed(self):
        """Tick what's running, once, so the page starts out agreeing with the board."""
        global _seeding
        registry = self.registry
        if registry is None or registry.device_setting(_LOCAL_DEVICE, _ROLES_SET) is True or not cpboot.writable():
            return
        registry.set_device_setting(_LOCAL_DEVICE, _ROLES_SET, True)
        _seeding = True
        try:
            with registry.batch():
                for peer in self.peers:
                    if peer.running() is not False:
                        registry.select(peer.kind, [peer.tick_id()])
        finally:
            _seeding = False


class _Hid(_Role):
    """The keyboard, mouse or gamepad, which ``usb_hid.devices`` says is on."""

    def running(self):
        return _running(self.kind)


class _Drive(_Role):
    """The board's CIRCUITPY drive on the host, which CircuitPython can't read back."""

    def __init__(self):
        _Role.__init__(self, "storage.out")

    def running(self):
        return None

    def tick_id(self):
        return self.name + ":drive"

    def _endpoints(self, state, caps):
        off = {"role": devside.ROLE}
        return [self.endpoint("drive", "CIRCUITPY drive", state, caps, device=_LOCAL_DEVICE),
                self.endpoint("off", "Not shared", endpointkit.AVAILABLE, off)]


def register(registry=None):
    """Register a provider for each thing this board can be over USB after a reset.

    Args:
        registry (endpointkit.Registry): where to register; endpointkit's own
            when None.

    Returns:
        list: the providers registered.

    Raises:
        OSError: this firmware has no ``usb_hid``, so it has no USB port to
            offer.
    """
    if usb_hid is None:
        raise OSError("this firmware has no usb_hid, so it can't be a USB device")
    reg = registry if registry is not None else endpointkit.registry
    try:
        os.remove(cpboot._TRIED_FILE)  # this program got to run, so the last start's roles fit
    except OSError:
        pass
    made = [_Hid(kind) for kind in _USAGE]
    made.append(_Drive())
    for provider in made:
        provider.registry = reg
        provider.peers = made
        reg.register(provider)
    return made
