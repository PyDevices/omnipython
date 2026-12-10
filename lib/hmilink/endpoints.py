# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Take control from an OSC app, chosen in Connections, in whichever app is open.

Register the provider and the device lists one more kind, ``osc``
("OSC", in Connections' MIDI group), with one endpoint: "OSC on port 8000".
Choosing it listens on that UDP port; an OSC app such as TouchOSC or
Open Stage Control sends there::

    import endpointkit
    from hmilink import endpoints

    endpoints.register()
    endpointkit.select("osc", "osc:8000")

An app that takes control input has an `hmilink.Device`. It hands the
device over while it's open, and what the OSC app sends drives it as a
panel's ops and commands would (`hmilink.osc` says what each message
becomes); its document's changes go back to the OSC app::

    stop = endpoints.serve(device)
    ...
    stop()                                  # when the app closes

The port belongs to the device, not to the app: it stays open as apps come
and go, and the newest app to `serve` gets what arrives. Messages that
arrive while no app takes them are dropped. Choosing OSC while an app is
open hands it to that app at once, and letting it go in Connections takes
it from the app.

Runs where `hmilink.osc` does: MicroPython and CPython with ``socket``,
and CircuitPython through its ``socketpool``.
"""

import sys

import endpointkit

from . import osc

#: The kind's name.
KIND = "osc"
#: The UDP port OSC is heard on, unless `register` is given another.
PORT = 8000

_providers = []
_devices = []  # newest last: the one that gets what arrives


def _pool():
    if sys.implementation.name != "circuitpython":
        return None
    import socketpool
    import wifi

    return socketpool.SocketPool(wifi.radio)


def _address():
    """This device's IPv4 address, to tell the OSC app where to send; None when unknown."""
    try:
        from omnipython import ssdp
    except ImportError:
        return None
    try:
        return ssdp.own_address()
    except Exception:  # noqa: BLE001 - only a hint under the endpoint's name
        return None


class _Share:
    """What an app's `hmilink.Device` holds: a view of the device's OSC port.

    The app closing its device lets go of the view, not of the port.
    """

    def __init__(self, link):
        self._link = link
        self.closed = False
        self.hmi_id = 0
        self.hmi_hello = False

    def busy(self):
        return False

    def recv(self):
        if self.closed:
            return None
        return self._link.recv()

    def send(self, frame):
        if self.closed:
            return
        # The port skips the echo to the app an op came from by this id.
        self._link.hmi_id = self.hmi_id
        self._link.send(frame)

    def close(self):
        self.closed = True


class OscPort(endpointkit.Provider):
    """The device's OSC port, under ``osc``: one endpoint, chosen to listen.

    Args:
        port (int): the UDP port.
        pool: a ``socketpool.SocketPool`` on CircuitPython; made from
            ``wifi.radio`` when None there.
        address (callable): this device's address for the hint under the
            endpoint, or None; found from the network when None.
    """

    kind = KIND
    name = "osc"

    def __init__(self, port=PORT, pool=None, address=None):
        endpointkit.Provider.__init__(self)
        self.port = port
        self.pool = pool
        self.address = address or _address
        #: The open `hmilink.osc.Link` while OSC is chosen, else None.
        self.link = None
        self._share = None

    def _caps(self):
        caps = {"port": self.port}
        if self.link is not None:
            ip = self.address()
            if ip:
                caps["detail"] = "Send to %s, port %d" % (ip, self.port)
        return caps

    def scan(self):
        state = endpointkit.CONNECTED if self.link is not None else endpointkit.AVAILABLE
        return [self.endpoint(str(self.port), "OSC on port %d" % self.port, state, caps=self._caps())]

    def apply(self, endpoint, chosen):
        if chosen and self.link is None:
            self.link = osc.serve(self.port, pool=self.pool or _pool())
            self._hand_over()
        elif not chosen and self.link is not None:
            link, self.link = self.link, None
            self._let_go()
            link.close()
        endpoint.state = endpointkit.CONNECTED if chosen else endpointkit.AVAILABLE
        endpoint.caps = self._caps()

    def poll(self):
        if self.link is not None and (self._share is None or self._share.closed):
            while self.link.recv() is not None:  # no app takes them
                pass
        return None

    def _hand_over(self):
        """Give the port to the newest app that serves, if there is one."""
        self._let_go()
        if self.link is not None and _devices:
            self._share = _Share(self.link)
            _devices[-1].add(self._share)

    def _let_go(self):
        share, self._share = self._share, None
        if share is not None:
            share.close()

    def stop(self):
        if self.link is not None:
            link, self.link = self.link, None
            self._let_go()
            link.close()


def serve(device):
    """Hand OSC to *device*, an `hmilink.Device`, while its app is open.

    It takes what arrives from the moment OSC is chosen, or at once if it
    already is. Returns a function that takes OSC back: call it when the
    app closes (applibs.app's ``scope.on_close`` takes it as it is), and the app
    before it, if one served, gets OSC again.
    """
    _devices.append(device)
    for provider in _providers:
        provider._hand_over()

    def stop():
        if device in _devices:
            _devices.remove(device)
            for provider in _providers:
                provider._hand_over()

    return stop


def register(registry=None, port=PORT):
    """Add the ``osc`` kind if it's new and register the OSC port, once; returns it.

    Args:
        registry (endpointkit.Registry): where to register; endpointkit's own
            when None.
        port (int): the UDP port to listen on when chosen.
    """
    if _providers:
        return _providers[0]
    if KIND not in endpointkit.KINDS:
        endpointkit.add_kind(KIND, endpointkit.ONE, "OSC", "tune", "MIDI")
    provider = OscPort(port)
    reg = registry if registry is not None else endpointkit.registry
    reg.register(provider)
    _providers.append(provider)
    return provider
