# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""A phone's Bluetooth tethering as an endpointkit ``net`` endpoint, so a picker can move the board's traffic onto it.

Register the provider, and each phone the board is paired with is listed
under ``net`` as "Bluetooth tethering (<address>)". Choosing one joins its
tethering (PAN), and the board's traffic goes through the phone once the phone
has given it an address; choosing a Wi-Fi network leaves the tethering and
moves traffic back::

    import endpointkit
    from endpointkit.providers import bt as btnet

    btnet.register()
    phone = endpointkit.endpoints("net")[0]   # bt-tether:a1b2c3d4e5f6
    endpointkit.select("net", phone.id)

Pair the phone first (from the phone, or with ``btclassic``), and turn on
Bluetooth tethering in its hotspot settings. Only the Pico W and Pico 2 W
have it: an ESP32's Bluetooth stack has no PAN, so `register` refuses there.

Letting go of a phone leaves its tethering, unlike Ethernet, which stays up:
a tether that stayed up would keep the default route the next choice took.
A choice isn't kept across a restart, since joining a phone's tethering
spends its data.
"""

import sys

import endpointkit


def _hex(addr):
    return "".join("%02x" % b for b in addr)


def _colons(addr):
    return ":".join("%02X" % b for b in addr)


class BtNet(endpointkit.Provider):
    """The phones the board is paired with, each a tethering to join.

    Args:
        bt: the radio, a ``btclassic.Bluetooth``.
        tether (callable): makes the tether on *bt*; ``btclassic.Tether``
            when None.
    """

    kind = "net"
    name = "bt-tether"
    remember = False

    def __init__(self, bt, tether=None):
        endpointkit.Provider.__init__(self)
        self.bt = bt
        self.make_tether = tether
        self.tether = None
        self.chosen = None   # the address joined, while chosen
        self._seen = None

    def scan(self):
        return self._list()

    def poll(self):
        before = self._seen
        found = self._list()
        return found if self._seen != before else None

    def _address(self):
        tether = self.tether
        if tether is None or self.chosen is None:
            return None
        try:
            if not tether.isconnected():
                return None
            return tether.ifconfig()[0]
        except OSError:
            return None

    def _list(self):
        try:
            paired = self.bt.paired()
        except OSError:
            paired = []
        address = self._address()
        found = []
        seen = []
        for addr in paired:
            here = address if addr == self.chosen else None
            label = "Bluetooth tethering (%s)" % _colons(addr)
            if here:
                label = "%s %s" % (label, here)
            caps = {"role": "uplink", "link": "tether", "address": here}
            state = endpointkit.CONNECTED if here else endpointkit.AVAILABLE
            found.append(self.endpoint(_hex(addr), label, state, caps))
            seen.append((_hex(addr), here))
        self._seen = seen
        return found

    def apply(self, endpoint, chosen):
        addr = bytes(int(endpoint.local_id[i:i + 2], 16) for i in range(0, 12, 2))
        if not chosen:
            if self.chosen == addr and self.tether is not None:
                self.chosen = None
                self.tether.disconnect()
            return
        if self.tether is None:
            make = self.make_tether
            if make is None:
                import btclassic

                make = btclassic.Tether
            self.tether = make(self.bt)
        if self.chosen is not None and self.chosen != addr:
            self.tether.disconnect()
        self.chosen = addr
        # Returns at once; the address arrives later, and a poll shows it.
        self.tether.connect(addr, timeout=0)
        self._seen = None

    def stop(self):
        if self.tether is not None:
            self.tether.deinit()
            self.tether = None
        self.chosen = None


_provider = []


def register(registry=None, bt=None):
    """Register the paired phones' tethering under ``net``.

    Registering again returns the provider already registered.

    Args:
        registry (endpointkit.Registry): where to register; endpointkit's own when None.
        bt: the radio, a ``btclassic.Bluetooth``; made here when None.

    Raises:
        OSError: this board's Bluetooth has no PAN (anything but a Pico W or Pico 2 W).
        ImportError: the firmware has no btclassic.
    """
    if not _provider:
        if bt is None:
            import btclassic

            if not hasattr(btclassic, "Tether") or sys.platform != "rp2":
                raise OSError("Bluetooth tethering needs a Pico W or Pico 2 W with btclassic")
            bt = btclassic.Bluetooth()
        registry = registry or endpointkit.registry
        _provider.append(registry.register(BtNet(bt)))
    return _provider[0]
