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
    import btdevice

    btdevice.register()
    endpointkit.select("keys.out", "bt-device-keys-out:0")
    # pair the board from the computer, then:
    btdevice.device("keys.out").type("Hello from the board\\n")

The endpoint is connected while a host is. A board runs one Bluetooth HID
role at a time, so these take the resource ``"bt.hid"``, as a Bluetooth
keyboard the board reads does, and choosing a second asks to stop the first.
Letting go stops the device and leaves the radio on. None of these choices is
kept across a restart.

Needs firmware with ``btclassic`` (an ESP32, or a Pico W or Pico 2 W).
"""

import endpointkit
from endpointkit import device as devside

#: The ``btclassic.HIDDevice`` descriptor each kind starts with.
DESCRIPTORS = {"keys.out": "KEYBOARD", "pointer.out": "MOUSE", "gamepad.out": "GAMEPAD"}

#: What the endpoint is called: whichever host pairs with the board.
LABEL = "Paired device over Bluetooth"


class BtDeviceProvider(endpointkit.Provider):
    """The board as one kind of Bluetooth HID device.

    Args:
        kind (str): ``keys.out``, ``pointer.out`` or ``gamepad.out``.
        bt: the radio, a ``btclassic.Bluetooth``; made when the device is
            first chosen when None.
        hid (callable): makes the device, as ``btclassic.HIDDevice`` does
            (that when None).
    """

    resources = ("bt.hid",)
    remember = False

    def __init__(self, kind, bt, hid=None):
        devside.add(kind)
        endpointkit.Provider.__init__(self, kind, devside.provider_name("bt", kind))
        self.bt = bt
        self.make = hid
        self.hid = None
        self._seen = None

    def _connected(self):
        try:
            return self.hid is not None and bool(self.hid.connected)
        except OSError:
            return False

    def scan(self):
        self._seen = self._connected()
        state = endpointkit.CONNECTED if self._seen else endpointkit.AVAILABLE
        return [self.endpoint("0", LABEL, state, {"role": devside.ROLE})]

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
        make = self.make
        if make is None or self.bt is None:
            import btclassic

            make = make or btclassic.HIDDevice
            # Made here, not at registering, so listing never touches the radio.
            self.bt = self.bt or btclassic.Bluetooth()
        descriptor = getattr(make, DESCRIPTORS[self.kind])
        self.hid = make(self.bt, descriptor)
        try:
            self.hid.connect()
        except OSError:
            pass  # no host yet: one that pairs with the board connects by itself
        self._seen = None

    def stop(self):
        hid, self.hid = self.hid, None
        if hid is not None:
            hid.deinit()


_providers = {}


def register(registry=None, bt=None, hid=None):
    """Register the board's Bluetooth keyboard, mouse and gamepad.

    Registering again returns the providers already registered.

    Args:
        registry (endpointkit.Registry): where to register; endpointkit's own when None.
        bt: the radio, a ``btclassic.Bluetooth``; made when a device is
            first chosen when None, so registering never touches it.
        hid (callable): stands in for ``btclassic.HIDDevice``.

    Returns:
        list: the three providers.

    Raises:
        ImportError: the firmware has no btclassic, or its btclassic has no HIDDevice.
    """
    if not _providers:
        if hid is None:
            import btclassic

            if not hasattr(btclassic, "HIDDevice"):
                raise ImportError("this btclassic has no HIDDevice")
        registry = registry or endpointkit.registry
        for kind in ("keys.out", "pointer.out", "gamepad.out"):
            _providers[kind] = registry.register(BtDeviceProvider(kind, bt, hid))
    return [_providers[k] for k in ("keys.out", "pointer.out", "gamepad.out")]


def device(kind):
    """The running ``btclassic.HIDDevice`` chosen under *kind*, or None."""
    provider = _providers.get(kind)
    return provider.hid if provider is not None else None
