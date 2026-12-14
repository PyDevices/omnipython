# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""A board's Wi-Fi networks as endpointkit ``net`` endpoints, joined from a picker.

Register the provider, and the networks in range appear under ``net`` in
every picker. The one the board is on is connected; one it knows (from
``secrets.py``, CircuitPython's ``settings.toml``, or an earlier join) is
joined when chosen; a new secured one needs its password first::

    import endpointkit
    from endpointkit.providers import wifi as wifinet

    wifinet.register()
    endpointkit.pair("wifi:Cafe", "espresso")   # joins and remembers it
    endpointkit.select("net", "wifi:Cafe")

The networks it joins are remembered the way `wifi_manager` remembers them,
so `wifi_manager.connect()` joins them again at the next boot.

A scan takes a few seconds (more on an ESP32), so the provider doesn't
scan on its own: `scan` (a picker's Scan button, through
`endpointkit.refresh`) asks for one, and the next `endpointkit.poll` starts
it. Registering lists only the network the board is on, so a board's start
doesn't wait for a scan. Where the interpreter has threads (MicroPython on
a board), the scan runs on one and the networks it found come back at a
later poll, so a poll never holds the interpreter for the scan. Elsewhere
the poll scans, and waits for it. Between scans, `poll` looks every
``rescan_ms`` at which network the board is on, which costs about a
millisecond. Joining waits for the network, up to
`wifi_manager.JOIN_TIMEOUT_S` seconds.

When a join fails and so does the way back to the network the board was
on, the board doesn't stay offline: the old network goes on joining in the
background, and `poll` moves on to the next saved network, one at a time,
each `wifi_manager.JOIN_TIMEOUT_S` seconds, until one answers.

Choosing another uplink leaves Wi-Fi up: nothing takes down a link it
didn't bring up. Choosing a Wi-Fi network again (`endpointkit.providers.eth` moves traffic to
Ethernet) makes the station carry the board's traffic once more.
"""

import boarddev

import sys

import endpointkit
import wifi_manager

#: How often, in milliseconds, `endpointkit.poll` checks which network the board is on.
RESCAN_MS = 3000

_ticks_ms = wifi_manager._ticks_ms
_ticks_diff = wifi_manager._ticks_diff


class WifiNet(endpointkit.Provider):
    """The board's Wi-Fi station.

    Args:
        radio: the station, as `wifi_manager` drives it. Default: the
            board's own, made when the provider is.
        rescan_ms (int): how often `poll` checks the network the board is on.
            Default: `RESCAN_MS`.
        timeout (int): seconds a join waits for the network.
        module (str): the module holding ``WIFI_SSID`` and ``WIFI_PASSWORD``,
            as in `wifi_manager.connect`.
        background (bool): scan on a thread of its own. Default: for the
            board's own station, where MicroPython has threads.
    """

    kind = "net"
    name = "wifi"
    resources = ("radio.wifi",)

    def __init__(self, radio=None, rescan_ms=None, timeout=wifi_manager.JOIN_TIMEOUT_S, module="secrets", background=None):
        endpointkit.Provider.__init__(self)
        own = radio is None
        self.radio = wifi_manager._radio() if own else radio
        self.rescan_ms = RESCAN_MS if rescan_ms is None else rescan_ms
        self.timeout = timeout
        self.module = module
        self.background = (own and _threads()) if background is None else background
        self._seen = {}  # ssid -> (rssi, secured), from the last scan
        self._wanted = False  # a scan was asked for: the next poll does it
        self._listed = False  # the registry has had the first list
        self._surveying = False  # a scan running on its thread
        self._surveyed = None  # what that scan found, until a poll takes it
        self._last = _ticks_ms()
        self._on = None  # (ssid, address) at the last look
        self._rejoin = None  # [saved networks, index, ticks_ms started] while offline

    def scan(self):
        # The first call is the registry listing what's known as the
        # provider registers, not someone asking to look.
        self._wanted = self._listed
        self._listed = True
        return self._list()

    def poll(self):
        self._keep_rejoining()
        if self._wanted and not self._surveying:
            self._wanted = False
            if not self.background:
                self._seen = self.radio.survey()
                return self._list()
            self._surveying = True
            import _thread

            _thread.start_new_thread(self._survey, ())
        if self._surveyed is not None:
            self._seen, self._surveyed = self._surveyed, None
            return self._list()
        if _ticks_diff(_ticks_ms(), self._last) < self.rescan_ms:
            return None
        # Which network the board is on costs a millisecond to read; the
        # list, with each network's saved password looked up, costs tens.
        self._last = _ticks_ms()
        if self._look() == self._on:
            return None
        return self._list()

    def _survey(self):
        # On the scan's own thread, not a background task: MicroPython's
        # scan() returns only when the whole scan is done, so a task would
        # stop everything for seconds. It lets go of the interpreter while it
        # listens, so beside a thread the screen and the other timers go on.
        try:
            found = self.radio.survey()
        except Exception as exc:  # noqa: BLE001 - said; the list stays as it was
            boarddev.log("endpointkit.providers.wifi", "The Wi-Fi scan failed.", exc)
            found = dict(self._seen)
        self._surveyed = found
        self._surveying = False

    def _settle_survey(self):
        """Wait for a scan running on its thread: a join can't start under it."""
        while self._surveying:
            _sleep_ms(10)

    def _look(self):
        current = self.radio.ssid()
        return (current, self.radio.ip() if current else None)

    def apply(self, endpoint, chosen):
        if not chosen:
            return
        ssid = endpoint.local_id
        if self.radio.ssid() != ssid:
            password = self._password(ssid)
            if password is None:
                raise OSError("%s needs its password: join it first" % ssid)
            self._join(ssid, password, OSError)
        # Another uplink (Ethernet) may carry traffic now; Wi-Fi takes it back.
        make_default = getattr(self.radio, "make_default", None)
        if make_default is not None:
            make_default()

    def pair(self, endpoint, secret=None):
        self._join(endpoint.local_id, secret or "", ValueError)

    def _join(self, ssid, password, error):
        # Joining leaves the network the board is on first. When the new one
        # fails, go back: a board reached over Wi-Fi (WebREPL, a browser
        # display) is otherwise cut off, with the error shown where nobody
        # can see it.
        self._rejoin = None
        self._settle_survey()
        before = self.radio.ssid()
        back = self._password(before) if before else None
        self._last = _ticks_ms() - self.rescan_ms  # the next poll shows where it ended up
        reason = self.radio.join(ssid, password, self.timeout)
        if reason is None:
            wifi_manager.remember(ssid, password)
            return
        if reason == "wrong password":
            message = "Wrong password for %s" % ssid
        else:
            message = "Couldn't join %s: %s" % (ssid, reason)
        if back is not None:
            again = self.radio.join(before, back, self.timeout)
            if again is None:
                message += ". Back on %s" % before
            else:
                message += ". Couldn't get back on %s: %s" % (before, again)
                if self._start_rejoining(before):
                    message += "; still trying in the background"
        raise error(message)

    def _start_rejoining(self, first):
        """Join the saved networks in the background, *first* first.  False
        where the radio can't join in the background."""
        if getattr(self.radio, "start", None) is None:
            return False
        saved = [n for n in wifi_manager._known(self.module) if n["ssid"] == first]
        saved += [n for n in wifi_manager._known(self.module) if n["ssid"] != first]
        if not saved:
            return False
        self._rejoin = [saved, 0, _ticks_ms()]
        self._start(saved[0])
        return True

    def _keep_rejoining(self):
        """While the board is offline after a failed way back, give each
        saved network a join's time, then start the next."""
        if self._rejoin is None or self._surveying:
            return  # a join can't start under a scan: the next poll tries
        if self.radio.ip():
            self._rejoin = None
            return
        saved, i, started = self._rejoin
        if _ticks_diff(_ticks_ms(), started) < self.timeout * 1000:
            return
        i = (i + 1) % len(saved)
        self._rejoin = [saved, i, _ticks_ms()]
        self._start(saved[i])

    def _start(self, n):
        boarddev.log("endpointkit.providers.wifi", "Joining %s in the background." % n["ssid"])
        try:
            self.radio.start(n["ssid"], n.get("password") or "")
        except OSError as exc:
            boarddev.log("endpointkit.providers.wifi", "Couldn't start joining %s." % n["ssid"], exc)

    def _password(self, ssid, known=None):
        """The password a known network was joined with; "" for an open one, None when unknown.
        *known* is `wifi_manager._known`'s list, when the caller has read it already."""
        for n in wifi_manager._known(self.module) if known is None else known:
            if n["ssid"] == ssid:
                return n.get("password") or ""
        seen = self._seen.get(ssid)
        if seen is not None and not seen[1]:
            return ""
        return None

    def _list(self):
        self._last = _ticks_ms()
        self._on = current, address = self._look()
        # The saved networks are read once for the whole list, not once a network.
        known = wifi_manager._known(self.module)
        names = sorted(self._seen, key=lambda s: -self._seen[s][0])
        if current and current not in self._seen:
            names.insert(0, current)
        found = []
        for ssid in names:
            rssi, secured = self._seen.get(ssid, (None, True))
            caps = {"role": "uplink", "rssi": rssi, "secured": secured}
            if ssid == current:
                caps["address"] = address
                found.append(self.endpoint(ssid, ssid, endpointkit.CONNECTED, caps))
            elif self._password(ssid, known) is not None:
                found.append(self.endpoint(ssid, ssid, endpointkit.AVAILABLE, caps))
            else:
                found.append(self.endpoint(ssid, ssid, endpointkit.NEEDS_PAIRING, caps, asks=endpointkit.PASSWORD))
        return found


def _threads():
    """Whether a scan can run on a thread: MicroPython with ``_thread``."""
    if sys.implementation.name != "micropython":
        return False
    try:
        import _thread  # noqa: F401
    except ImportError:
        return False
    return True


def _sleep_ms(ms):
    import time

    sleep_ms = getattr(time, "sleep_ms", None)
    if sleep_ms is not None:
        sleep_ms(ms)
    else:
        time.sleep(ms / 1000)


_provider = []


def register(registry=None, radio=None):
    """Register the board's Wi-Fi, and choose the network it's on when ``net`` has no choice yet.

    Registering again returns the provider already registered.

    Args:
        registry (endpointkit.Registry): where to register; endpointkit's own when None.
        radio: as in `WifiNet`.
    """
    if not _provider:
        registry = registry or endpointkit.registry
        provider = registry.register(WifiNet(radio))
        _provider.append(provider)
        current = provider.radio.ssid()
        if current and not registry.chosen("net"):
            registry.select("net", "wifi:" + current)
    return _provider[0]
