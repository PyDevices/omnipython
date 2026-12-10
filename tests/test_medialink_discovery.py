# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""medialink's discovery beyond mDNS.

Hotspot: who hosts, who joins, and the way back to the house network,
against a stand-in for ``wifi.radio``. BLE: an advertisement heard by a
scan, over bledev's in-process fake radio.
"""

import contextlib
import sys
import types
import unittest
from unittest import mock

import _env  # noqa: F401  (puts lib/ on sys.path)

from medialink import discovery


class FakeRadio:
    def __init__(self, house=True):
        self.calls = []
        self.ipv4_address = "192.168.1.50" if house else None
        self.ipv4_gateway = "192.168.1.1" if house else None
        self.ipv4_address_ap = None
        self.joinable = {"kitchen"}

    def start_ap(self, ssid, password):
        self.calls.append(("start_ap", ssid, password))
        self.ipv4_address_ap = "192.168.4.1"

    def stop_ap(self):
        self.calls.append(("stop_ap",))
        self.ipv4_address_ap = None

    def connect(self, ssid, password="", *, timeout=None):
        self.calls.append(("connect", ssid, password))
        if ssid not in self.joinable:
            raise ConnectionError("No network with that ssid")
        self.ipv4_address = "192.168.4.2"
        self.ipv4_gateway = "192.168.4.1"

    def stop_station(self):
        self.calls.append(("stop_station",))
        self.ipv4_address = None

    def start_station(self):
        self.calls.append(("start_station",))


class HotspotTest(unittest.TestCase):
    def setUp(self):
        self.radio = FakeRadio()
        self.rejoined = []
        module = types.ModuleType("wifi")
        module.radio = self.radio
        manager = types.ModuleType("wifi_manager")
        manager.connect = lambda **kw: self.rejoined.append(kw)
        self.saved = {name: sys.modules.get(name) for name in ("wifi", "wifi_manager")}
        sys.modules["wifi"] = module
        sys.modules["wifi_manager"] = manager

    def tearDown(self):
        for name, saved in self.saved.items():
            if saved is None:
                del sys.modules[name]
            else:
                sys.modules[name] = saved

    def test_the_name_that_sorts_first_hosts(self):
        finder = discovery.Hotspot("secret123")
        finder.advertise("garage", 47800)
        self.assertEqual(finder.find("kitchen"), [])
        self.assertEqual(self.radio.calls, [("start_ap", "garage", "secret123")])
        # Asking again doesn't start it twice.
        self.assertEqual(finder.find("kitchen"), [])
        self.assertEqual(len(self.radio.calls), 1)
        finder.deinit()
        self.assertEqual(self.radio.calls[-1], ("stop_ap",))
        self.assertEqual(self.rejoined, [])

    def test_the_other_joins_and_finds_the_host(self):
        finder = discovery.Hotspot("secret123")
        finder.advertise("kitchen", 47800)
        self.radio.joinable = {"garage"}
        self.assertEqual(finder.find("garage"), [("garage", ("192.168.4.1", 47800))])
        self.assertEqual(self.radio.calls, [("connect", "garage", "secret123")])

    def test_leaving_rejoins_the_house_network(self):
        finder = discovery.Hotspot("secret123")
        finder.advertise("kitchen", 47800)
        self.radio.joinable = {"garage"}
        finder.find("garage")
        finder.deinit()
        self.assertEqual(self.radio.calls[1:], [("stop_station",), ("start_station",)])
        self.assertEqual(len(self.rejoined), 1)

    def test_a_board_that_was_off_the_network_stays_off(self):
        self.radio.ipv4_address = None
        finder = discovery.Hotspot("secret123")
        finder.advertise("kitchen", 47800)
        self.radio.joinable = {"garage"}
        finder.find("garage")
        finder.deinit()
        self.assertEqual(self.rejoined, [])

    def test_no_name_is_the_board_name(self):
        named = mock.patch.object(discovery, "boarddev", types.SimpleNamespace(name=lambda: "attic"))
        named.start()
        self.addCleanup(named.stop)
        finder = discovery.Hotspot("secret123")
        finder.advertise(None, 47800)
        self.assertEqual(finder.find("kitchen"), [])
        self.assertEqual(self.radio.calls, [("start_ap", "attic", "secret123")])

    def test_a_host_not_up_yet_is_an_empty_answer(self):
        finder = discovery.Hotspot("secret123")
        finder.advertise("kitchen", 47800)
        self.radio.joinable = set()
        self.assertEqual(finder.find("garage"), [])

    def test_a_failed_join_is_an_empty_answer_where_connectionerror_isnt_built_in(self):
        # MicroPython has no ConnectionError built in: wifi raises its own,
        # a subclass of OSError, and a failed join must still come back empty.
        import builtins

        saved = builtins.ConnectionError
        del builtins.ConnectionError
        try:

            def refuse(ssid, password="", *, timeout=None):
                raise OSError("No network with that ssid")

            self.radio.connect = refuse
            finder = discovery.Hotspot("secret123")
            finder.advertise("kitchen", 47800)
            self.assertEqual(finder.find("garage"), [])
        finally:
            builtins.ConnectionError = saved

    def test_leaving_survives_a_failed_rejoin_where_connectionerror_isnt_built_in(self):
        import builtins

        def refuse(**kw):
            raise OSError("house network gone")

        sys.modules["wifi_manager"].connect = refuse
        finder = discovery.Hotspot("secret123")
        finder.advertise("kitchen", 47800)
        self.radio.joinable = {"garage"}
        finder.find("garage")
        saved = builtins.ConnectionError
        del builtins.ConnectionError
        try:
            finder.deinit()
        finally:
            builtins.ConnectionError = saved

    def test_ssid_and_host_override_the_names(self):
        finder = discovery.Hotspot("secret123", ssid="walkies", host=True)
        finder.advertise("zebra", 47800)
        finder.find("apple")
        self.assertEqual(self.radio.calls, [("start_ap", "walkies", "secret123")])

    def test_a_short_password_is_refused(self):
        with self.assertRaises(ValueError):
            discovery.Hotspot("short")

    def test_no_radio_says_so(self):
        sys.modules["wifi"] = types.ModuleType("wifi")
        with self.assertRaises(OSError):
            discovery.Hotspot("secret123")


class MDNSTest(unittest.TestCase):
    def setUp(self):
        test = self

        class Server:
            def __init__(self, interface):
                self.instance_name = None

            def advertise_service(self, **kw):
                test.advertised = (self.instance_name, kw)

        module = types.ModuleType("mdns")
        module.Server = Server
        self.saved = sys.modules.get("mdns")
        sys.modules["mdns"] = module

    def tearDown(self):
        if self.saved is None:
            del sys.modules["mdns"]
        else:
            sys.modules["mdns"] = self.saved

    def test_no_name_is_the_board_name(self):
        named = mock.patch.object(discovery, "boarddev", types.SimpleNamespace(name=lambda: "hall"))
        named.start()
        self.addCleanup(named.stop)
        discovery.MDNS().advertise(None, 47800)
        self.assertEqual(self.advertised, ("hall", {"service_type": "_medialink", "protocol": "_udp", "port": 47800}))


class BLETest(unittest.TestCase):
    def setUp(self):
        from bledev.fake import Air, FakeBLE

        self.air = Air()
        self.board = FakeBLE(air=self.air)
        self.other = FakeBLE(air=self.air)
        self.computer = FakeBLE(air=self.air, peripheral=False)

    def test_the_beacon_round_trips(self):
        data = discovery.pack_beacon("192.168.1.40", 47800)
        self.assertEqual(len(data), 8)
        self.assertEqual(discovery.unpack_beacon(data), ("192.168.1.40", 47800))
        self.assertIsNone(discovery.unpack_beacon(b"XX" + data[2:]))
        self.assertIsNone(discovery.unpack_beacon(b"ML"))

    def test_a_board_is_found_by_name(self):
        board = discovery.BLE(self.board)
        other = discovery.BLE(self.other)
        board.advertise("kitchen", 47800, address="192.168.1.40")
        other.advertise("garage", 47801, address="192.168.1.41")
        try:
            finder = discovery.BLE(self.computer)
            self.assertEqual(finder.find("kitchen", timeout=0.5), [("kitchen", ("192.168.1.40", 47800))])
            self.assertEqual(
                sorted(finder.find(timeout=0.3)),
                [("garage", ("192.168.1.41", 47801)), ("kitchen", ("192.168.1.40", 47800))],
            )
            self.assertEqual(finder.find("nobody", timeout=0.2), [])
        finally:
            board.deinit()
            other.deinit()

    def test_no_name_advertises_the_board_name(self):
        named = mock.patch.object(discovery, "boarddev", types.SimpleNamespace(name=lambda: "porch"))
        named.start()
        self.addCleanup(named.stop)
        board = discovery.BLE(self.board)
        try:
            board.advertise(None, 47800, address="192.168.1.40")
            finder = discovery.BLE(self.computer)
            self.assertEqual(finder.find("porch", timeout=0.5), [("porch", ("192.168.1.40", 47800))])
        finally:
            board.deinit()

    def test_deinit_stops_advertising(self):
        board = discovery.BLE(self.board)
        board.advertise("kitchen", 47800, address="192.168.1.40")
        board.deinit()
        self.assertEqual(self.air.adverts, [])
        self.assertEqual(discovery.BLE(self.computer).find(timeout=0.2), [])

    def test_a_computer_cannot_advertise(self):
        from bledev import UnsupportedError

        with self.assertRaises(UnsupportedError):
            finder = discovery.BLE(self.computer)
            finder.advertise("desk", 47800, address="192.168.1.43")
            finder._task.result(1)


class StaticRadio(FakeRadio):
    """A station on a fixed address. Without DHCP it keeps that address
    and gateway on whatever network it joins, so the host is never found."""

    HOUSE = ("192.168.1.40", "255.255.255.0", "192.168.1.1", "192.168.1.1")

    def __init__(self):
        super().__init__()
        self.ipv4_address = self.HOUSE[0]
        self.ipv4_static = self.HOUSE

    def start_dhcp(self):
        self.calls.append(("start_dhcp",))
        self.ipv4_static = None

    def set_ipv4_address(self, *, ipv4, netmask, gateway, ipv4_dns=None):
        self.calls.append(("set_ipv4_address", ipv4, netmask, gateway, ipv4_dns))
        self.ipv4_static = (ipv4, netmask, gateway, ipv4_dns)

    def connect(self, ssid, password="", *, timeout=None):
        if self.ipv4_static is None:
            return super().connect(ssid, password, timeout=timeout)
        self.calls.append(("connect", ssid, password))
        self.ipv4_address, _, self.ipv4_gateway, _ = self.ipv4_static


class StaticAddressTest(unittest.TestCase):
    tearDown = HotspotTest.tearDown

    def setUp(self):
        HotspotTest.setUp(self)
        self.radio = StaticRadio()
        sys.modules["wifi"].radio = self.radio

    def test_a_board_on_a_fixed_address_joins(self):
        finder = discovery.Hotspot("secret123")
        finder.advertise("panel", 47800)
        self.assertEqual(finder.find("kitchen"), [("kitchen", ("192.168.4.1", 47800))])
        self.assertLess(self.radio.calls.index(("start_dhcp",)), self.radio.calls.index(("connect", "kitchen", "secret123")))

    def test_leaving_puts_the_fixed_address_back_before_rejoining(self):
        finder = discovery.Hotspot("secret123")
        finder.advertise("panel", 47800)
        finder.find("kitchen")
        finder.deinit()
        self.assertEqual(self.radio.calls[-1], ("set_ipv4_address",) + StaticRadio.HOUSE)
        self.assertEqual(len(self.rejoined), 1)

    def test_a_join_that_never_landed_still_puts_it_back(self):
        finder = discovery.Hotspot("secret123")
        finder.advertise("panel", 47800)
        self.radio.joinable = set()
        self.assertEqual(finder.find("kitchen"), [])
        finder.deinit()
        self.assertEqual(self.radio.calls[-1], ("set_ipv4_address",) + StaticRadio.HOUSE)
        self.assertEqual(len(self.rejoined), 1)


if __name__ == "__main__":
    unittest.main()


class FakeSsdp(types.ModuleType):
    """``omnipython.ssdp`` with no network: advertise records, search returns canned answers."""

    NAME_HEADER = "NAME.OMNIPYTHON.ORG"

    def __init__(self, answers=(), can_advertise=True):
        super().__init__("ssdp")
        self.answers = list(answers)
        self.advertised = []
        self.can_advertise = can_advertise

    def advertise(self, name, **kw):
        if not self.can_advertise:
            raise OSError("can't join a multicast group")
        entry = types.SimpleNamespace(name=name, uuid="self-uuid", kw=kw, withdrawn=False)
        entry.withdraw = lambda: setattr(entry, "withdrawn", True)
        self.advertised.append(entry)
        return entry

    def search(self, kind=None, seconds=2):
        self.asked = kind
        return list(self.answers)


@contextlib.contextmanager
def ssdp_as(fake):
    """Stand *fake* in for ``omnipython.ssdp``; None makes it missing."""
    import omnipython

    real = omnipython.__dict__.pop("ssdp", None)
    try:
        with mock.patch.dict(sys.modules, {"omnipython.ssdp": fake}):
            yield
    finally:
        omnipython.__dict__.pop("ssdp", None)
        if real is not None:
            omnipython.ssdp = real


def _answer(name, host, port, usn="uuid:x"):
    return {"name.omnipython.org": name, "port.medialink.omnipython.org": str(port), "host": host, "usn": usn}


class SsdpTest(unittest.TestCase):
    def setUp(self):
        self.ssdp = FakeSsdp([_answer("kitchen", "10.0.0.5", 47800), _answer("garage", "10.0.0.6", 47801), _answer("me", "10.0.0.9", 1, "uuid:self-uuid::x"), {"host": "10.0.0.7"}])
        self.enterContext(ssdp_as(self.ssdp))

    def test_advertise_is_unlisted_and_carries_the_port(self):
        finder = discovery.SSDP()
        finder.advertise("porch", 47800)
        entry = self.ssdp.advertised[0]
        self.assertEqual(entry.name, "porch")
        self.assertEqual(entry.kw["kind"], "medialink")
        self.assertFalse(entry.kw["listed"])
        self.assertEqual(entry.kw["headers"], {discovery.PORT_HEADER: "47800"})
        finder.deinit()
        self.assertTrue(entry.withdrawn)

    def test_find_reads_names_and_ports_and_skips_itself(self):
        finder = discovery.SSDP()
        finder.advertise("me", 1)
        self.assertEqual(finder.find(), [("kitchen", ("10.0.0.5", 47800)), ("garage", ("10.0.0.6", 47801))])
        self.assertEqual(finder.find("garage"), [("garage", ("10.0.0.6", 47801))])
        self.assertEqual(self.ssdp.asked, "medialink")


class NetworkTest(unittest.TestCase):
    def test_uses_what_there_is_and_merges(self):
        ssdp = FakeSsdp([_answer("kitchen", "10.0.0.5", 47800)])
        with ssdp_as(ssdp), mock.patch.dict(sys.modules, {"mdns": None}):
            finder = discovery.Network()
            self.assertEqual(finder.methods, ["ssdp"])
            finder.advertise("porch", 47800)
            self.assertEqual(finder.find(), [("kitchen", ("10.0.0.5", 47800))])

    def test_an_advertiser_that_cant_is_left_out(self):
        ssdp = FakeSsdp(can_advertise=False)
        with ssdp_as(ssdp), mock.patch.dict(sys.modules, {"mdns": None}):
            finder = discovery.Network()
            with self.assertRaises(OSError):
                finder.advertise("porch", 47800)

    def test_neither_is_an_error(self):
        with ssdp_as(None), mock.patch.dict(sys.modules, {"mdns": None}):
            with self.assertRaises(OSError):
                discovery.Network()
