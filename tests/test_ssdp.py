# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""ssdp: the description a computer fetches, the answers to its searches, and reading answers."""

import os
import sys
import types
import unittest
import xml.etree.ElementTree as ET
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "lib")]

import boardssdp  # noqa: E402

NS = {"u": "urn:schemas-upnp-org:device-1-0"}


class FakeUdp:
    """A UDP socket that keeps what is sent and hands out a queue of datagrams."""

    def __init__(self, inbox=()):
        self.inbox = list(inbox)
        self.sent = []

    def sendto(self, data, dest):
        self.sent.append((data, dest))

    def recvfrom(self, n):
        if not self.inbox:
            raise OSError(11)
        return self.inbox.pop(0)

    def close(self):
        pass


def _service(sock):
    # A service around a fake socket, with no timer and no web server.
    s = boardssdp._Service.__new__(boardssdp._Service)
    s._sock = sock
    s._dest = (boardssdp.GROUP, boardssdp.PORT)
    s._buf = bytearray(1536)
    s._web = None
    s.entries = []
    s._last_announce = boardssdp._now_ms()
    s._timer = None
    return s


def _msearch(st):
    return ('M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: "ssdp:discover"\r\nMX: 1\r\nST: %s\r\n\r\n' % st).encode()


class Description(unittest.TestCase):
    def test_fields(self):
        e = boardssdp.Entry(None, "Kitchen <display>", "/", "display", 80, "/description.xml", "RemoteDisplay", None)
        root = ET.fromstring(e.description("10.0.0.5"))
        dev = root.find("u:device", NS)
        self.assertEqual(dev.find("u:friendlyName", NS).text, "Kitchen <display>")
        self.assertEqual(dev.find("u:deviceType", NS).text, "urn:omnipython-org:device:display:1")
        self.assertEqual(dev.find("u:presentationURL", NS).text, "http://10.0.0.5/")
        self.assertEqual(dev.find("u:UDN", NS).text, "uuid:" + e.uuid)
        self.assertEqual(e.location("10.0.0.5"), "http://10.0.0.5/description.xml")

    def test_no_page(self):
        e = boardssdp.Entry(None, "Board", None, "board", None, "/description.xml", None, None)
        dev = ET.fromstring(e.description("10.0.0.5")).find("u:device", NS)
        self.assertIsNone(dev.find("u:presentationURL", NS))
        # The board's web server serves it, on port 80.
        self.assertEqual(e.location("10.0.0.5"), "http://10.0.0.5/ssdp/%s.xml" % e.uuid)

    def test_page_on_another_port_and_elsewhere(self):
        e = boardssdp.Entry(None, "B", ":8266/", "board", 80, "/d.xml", None, None)
        self.assertIn(b"<presentationURL>http://10.0.0.5:8266/</presentationURL>", e.description("10.0.0.5"))
        e = boardssdp.Entry(None, "B", "https://example.org/x", "board", 80, "/d.xml", None, None)
        self.assertIn(b"<presentationURL>https://example.org/x</presentationURL>", e.description("10.0.0.5"))

    def test_uuid_is_stable_and_differs_by_name(self):
        a = boardssdp._uuid_for("board", "one")
        self.assertEqual(a, boardssdp._uuid_for("board", "one"))
        self.assertNotEqual(a, boardssdp._uuid_for("board", "two"))
        self.assertEqual([len(p) for p in a.split("-")], [8, 4, 4, 4, 12])

    def test_a_computer_without_unique_id_or_uuid_still_has_an_id(self):
        # MicroPython's unix and Windows ports: no machine.unique_id, no uuid.
        from unittest import mock

        with mock.patch.dict(sys.modules, {"machine": object(), "microcontroller": None, "uuid": None}):
            first = boardssdp._uuid_for("chess")
            self.assertEqual(first, boardssdp._uuid_for("chess"))
        with mock.patch.dict(sys.modules, {"machine": object(), "microcontroller": None, "uuid": None}), mock.patch(
            "builtins.open", side_effect=OSError
        ), mock.patch.dict(os.environ, {"COMPUTERNAME": "DESK-1"}):
            self.assertEqual(boardssdp._computer_id(), b"DESK-1")

    def test_device_type(self):
        self.assertEqual(boardssdp.device_type("board"), "urn:omnipython-org:device:board:1")
        self.assertEqual(boardssdp.device_type("urn:x:device:y:1"), "urn:x:device:y:1")


class OwnAddress(unittest.TestCase):
    def setUp(self):
        self._network = sys.modules.get("network")
        self._routed = boardssdp._routed_address

    def tearDown(self):
        if self._network is None:
            sys.modules.pop("network", None)
        else:
            sys.modules["network"] = self._network
        boardssdp._routed_address = self._routed

    def test_wifi_off_on_an_esp32_without_ethernet_has_no_address(self):
        # An ESP32's LAN() wants its PHY settings, so making one bare raises.
        class WLAN:
            def __init__(self, _iface):
                pass

            def ifconfig(self):
                return ("0.0.0.0", "0.0.0.0", "0.0.0.0", "0.0.0.0")

        def LAN():
            raise TypeError("'phy_addr' argument required")

        network = type(sys)("network")
        network.STA_IF = 0
        network.WLAN = WLAN
        network.LAN = LAN
        sys.modules["network"] = network
        boardssdp._routed_address = lambda: None
        self.assertIsNone(boardssdp.own_address())

    def test_failed_wlan_probe_falls_through_to_existing_lan(self):
        wlan = mock.Mock(side_effect=RuntimeError("Wifi Unknown Error 0xffffffff"))
        lan = types.SimpleNamespace(ifconfig=lambda: ("192.0.2.2",))
        network = types.SimpleNamespace(STA_IF=0, WLAN=wlan, LAN=lambda: lan)
        with mock.patch.dict(sys.modules, {"network": network, "board_peripherals": None}):
            self.assertEqual(boardssdp.own_address(), "192.0.2.2")
        wlan.assert_called_once_with(0)

class Answers(unittest.TestCase):
    def setUp(self):
        self._own = boardssdp.own_address
        boardssdp.own_address = lambda: "10.0.0.5"
        self.sock = FakeUdp()
        self.svc = _service(self.sock)
        self.entry = boardssdp.Entry(self.svc, "Den display", "/", "display", 80, "/description.xml", None, None)
        self.svc.entries.append(self.entry)

    def tearDown(self):
        boardssdp.own_address = self._own

    def _ask(self, st):
        self.sock.sent = []
        self.sock.inbox = [(_msearch(st), ("10.0.0.9", 50000))]
        self.svc._poll()
        return [boardssdp._headers(d)[1] for d, _ in self.sock.sent], [to for _, to in self.sock.sent]

    def test_all(self):
        answers, to = self._ask("ssdp:all")
        self.assertEqual(sorted(a["st"] for a in answers), sorted(["upnp:rootdevice", "uuid:" + self.entry.uuid, self.entry.type]))
        self.assertEqual(set(to), {("10.0.0.9", 50000)})
        self.assertTrue(all(a["location"] == "http://10.0.0.5/description.xml" for a in answers))

    def test_by_type_and_uuid(self):
        answers, _ = self._ask(self.entry.type)
        self.assertEqual([a["usn"] for a in answers], ["uuid:%s::%s" % (self.entry.uuid, self.entry.type)])
        answers, _ = self._ask("uuid:" + self.entry.uuid)
        self.assertEqual(len(answers), 1)
        answers, _ = self._ask("urn:omnipython-org:device:board:1")
        self.assertEqual(answers, [])

    def test_ignores_notify_and_junk(self):
        self.sock.inbox = [(b"NOTIFY * HTTP/1.1\r\nNT: upnp:rootdevice\r\n\r\n", ("10.0.0.9", 1900)), (b"\xff\xfe", ("10.0.0.9", 1900))]
        self.svc._poll()
        self.assertEqual(self.sock.sent, [])

    def test_withdraw_says_byebye_and_closes(self):
        self.svc.close = lambda: setattr(self, "closed", True)
        self.entry.withdraw()
        self.assertFalse(self.entry.advertised)
        kinds = {boardssdp._headers(d)[1]["nts"] for d, _ in self.sock.sent}
        self.assertEqual(kinds, {"ssdp:byebye"})
        self.assertTrue(getattr(self, "closed", False))

    def test_answers_carry_the_name_and_extra_headers(self):
        self.entry.headers = {"PORT.MEDIALINK.OMNIPYTHON.ORG": "47800"}
        answers, _ = self._ask(self.entry.type)
        self.assertEqual(answers[0]["name.omnipython.org"], "Den display")
        self.assertEqual(answers[0]["port.medialink.omnipython.org"], "47800")

    def test_an_unlisted_entry_answers_only_for_its_kind(self):
        self.entry.listed = False
        self.assertEqual(self._ask("ssdp:all")[0], [])
        self.assertEqual(self._ask("upnp:rootdevice")[0], [])
        self.assertEqual(len(self._ask(self.entry.type)[0]), 1)
        self.sock.sent = []
        self.svc.notify(self.entry, "ssdp:alive")
        self.assertEqual([boardssdp._headers(d)[1]["nt"] for d, _ in self.sock.sent], [self.entry.type])

    def test_search_reads_what_the_service_answers(self):
        answers, _ = self._ask("ssdp:all")
        replies = [(d, ("10.0.0.5", 1900)) for d, _ in self.sock.sent]
        q = boardssdp.Search("ssdp:all", sock=FakeUdp(replies + [(b"NOTIFY * HTTP/1.1\r\n\r\n", ("10.0.0.7", 1900))]))
        found = q.read()
        self.assertEqual(len(found), 3)
        self.assertTrue(all(f["host"] == "10.0.0.5" for f in found))
        self.assertEqual(q.read(), [])

    def test_burst_is_answered_over_several_polls(self):
        addrs = [("10.0.0.9", 50000 + i) for i in range(8)]
        self.sock.inbox = [
            (_msearch("urn:omnipython-org:device:other:1" if i % 4 == 3 else self.entry.type), a) for i, a in enumerate(addrs)
        ]
        expected = [a for i, a in enumerate(addrs) if i % 4 != 3]
        polls = 0
        while self.sock.inbox and polls < 10:
            self.svc._poll()
            polls += 1
            if polls == 1:
                self.assertTrue(self.sock.inbox)
        self.assertGreater(polls, 1)
        self.assertEqual([to for _, to in self.sock.sent], expected)

        # Non-M-SEARCH traffic does not consume the M-SEARCH budget.
        self.sock.sent = []
        notify = (b"NOTIFY * HTTP/1.1\r\nNT: upnp:rootdevice\r\n\r\n", ("10.0.0.8", 1900))
        self.sock.inbox = [notify] * 8 + [(_msearch(self.entry.type), ("10.0.0.9", 50100)), (_msearch(self.entry.type), ("10.0.0.9", 50101))]
        self.svc._poll()
        self.assertEqual(self.sock.inbox, [])
        self.assertEqual([to for _, to in self.sock.sent], [("10.0.0.9", 50100), ("10.0.0.9", 50101)])

    def test_non_matching_st_skips_own_address_and_caches_per_poll(self):
        calls = []
        boardssdp.own_address = lambda: (calls.append(1), "10.0.0.5")[1]
        self.sock.inbox = [(_msearch("urn:omnipython-org:device:other:1"), ("10.0.0.9", 50000))]
        self.svc._poll()
        self.assertEqual((calls, self.sock.sent), ([], []))
        self.sock.inbox = [(_msearch(self.entry.type), ("10.0.0.9", 50001)), (_msearch(self.entry.type), ("10.0.0.9", 50002))]
        self.svc._poll()
        self.assertEqual((len(calls), len(self.sock.sent)), (1, 2))
        self.sock.inbox = [(_msearch(self.entry.type), ("10.0.0.9", 50003))]
        self.svc._poll()
        self.assertEqual(len(calls), 2)

    def test_msearch_header_parse_is_case_insensitive_and_tolerates_spaces(self):
        self.svc.entries.append(boardssdp.Entry(self.svc, "Mixed", "/", "urn:example:device:Demo:1", 80, "/m.xml", None, None))
        variants = (
            b'M-SEARCH * HTTP/1.1\r\nhost: 239.255.255.250:1900\r\nman: "ssdp:discover"\r\nst: urn:example:device:Demo:1\r\n\r\n',
            b'M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\n  Man :  "ssdp:discover"  \r\n  sT :   urn:example:device:Demo:1  \r\n\r\n',
            b'M-SEARCH * HTTP/1.1\r\nMAN:"ssdp:discover"\r\nST:urn:example:device:Demo:1\r\n\r\n',
        )
        for idx, pkt in enumerate(variants):
            self.sock.sent = []
            self.sock.inbox = [(pkt, ("10.0.0.9", 51000 + idx))]
            self.svc._poll()
            self.assertEqual([boardssdp._headers(d)[1]["st"] for d, _ in self.sock.sent], ["urn:example:device:Demo:1"])
        self.sock.sent = []
        self.sock.inbox = [
            (b'M-SEARCH * HTTP/1.1\r\nMAN: "ssdp:discover"\r\nST: \xff\xfe\r\n\r\n', ("10.0.0.9", 51010)),
            (b'M-SEARCH * HTTP/1.1\r\nMAN: "other"\r\nST: ssdp:all\r\n\r\n', ("10.0.0.9", 51011)),
        ]
        self.svc._poll()
        self.assertEqual(self.sock.sent, [])


class _Pool:
    """A socket module with only the names a desktop MicroPython port has."""

    AF_INET = 2
    SOCK_DGRAM = 2

    def __init__(self, **options):
        self.made = []
        for name, value in options.items():
            setattr(self, name, value)

    def socket(self, family, kind):
        sock = _OptionSocket()
        self.made.append(sock)
        return sock

    def getaddrinfo(self, host, port):
        return [(self.AF_INET, self.SOCK_DGRAM, 0, "", (host, port))]


class _OptionSocket(FakeUdp):
    def __init__(self):
        FakeUdp.__init__(self)
        self.options = []
        self.bound = None

    def setsockopt(self, level, option, value):
        self.options.append((level, option, value))

    def bind(self, addr):
        self.bound = addr

    def setblocking(self, flag):
        pass


class SearchOnAComputer(unittest.TestCase):
    """Search from the routed address with whatever multicast options the port's socket names."""

    def setUp(self):
        self._saved = boardssdp._pool, boardssdp._routed_address
        boardssdp._routed_address = lambda: "192.168.1.20"

    def tearDown(self):
        boardssdp._pool, boardssdp._routed_address = self._saved

    def _search(self, pool):
        boardssdp._pool = lambda: pool
        q = boardssdp.Search("roku:ecp")
        q.send()
        return pool.made[0]

    def test_windows_micropython_has_no_ip_multicast_if(self):
        sock = self._search(_Pool(IPPROTO_IP=0, IP_MULTICAST_TTL=10))
        self.assertEqual(sock.options, [(0, 10, 2)])
        self.assertEqual(sock.bound, ("192.168.1.20", 0))
        self.assertEqual(len(sock.sent), 1)

    def test_unix_micropython_names_neither_option(self):
        sock = self._search(_Pool())
        self.assertEqual(sock.options, [])
        self.assertEqual(sock.bound, ("192.168.1.20", 0))
        self.assertEqual(len(sock.sent), 1)

    def test_cpython_sets_the_interface_and_ttl(self):
        sock = self._search(_Pool(IPPROTO_IP=0, IP_MULTICAST_IF=32, IP_MULTICAST_TTL=33))
        self.assertEqual(sock.options, [(0, 32, bytes([192, 168, 1, 20])), (0, 33, 2)])


if __name__ == "__main__":
    unittest.main()
