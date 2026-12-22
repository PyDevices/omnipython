# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Tests for ``midiports.rtpmidi``, runnable under pytest/CPython and MicroPython."""

import os
import struct
import sys
import time

_here = __file__ if "__file__" in globals() else sys.argv[0]
_sep = "\\" if "\\" in _here else "/"
_HERE = _here.rsplit(_sep, 1)[0] if _sep in _here else "."
_PKG_ROOT = _HERE.rsplit(_sep, 1)[0] if _sep in _HERE else ".."
_REPO_ROOT = _PKG_ROOT.rsplit(_sep, 2)[0] if _PKG_ROOT.count(_sep) >= 2 else "."
for _p in (
    _PKG_ROOT,
    _HERE,
    _REPO_ROOT + _sep + "lib",
    _REPO_ROOT + _sep + "packages" + _sep + "endpointkit",
    ".",
    "lib",
    "endpointkit",
):
    if _p not in sys.path:
        try:
            os.stat(_p)
            sys.path.insert(0, _p)
        except OSError:
            pass

import midiports  # noqa: E402
from midiports import onboard, rtpmidi  # noqa: E402


if hasattr(time, "sleep_ms"):
    _sleep_ms = time.sleep_ms
else:

    def _sleep_ms(ms):
        time.sleep(ms / 1000.0)


_PORT_BASE = 36100 + (os.getpid() % 500 if hasattr(os, "getpid") else 17) * 10


def _next_port():
    global _PORT_BASE
    p = _PORT_BASE
    _PORT_BASE += 2
    return p


def _open_host(name, **kw):
    for _ in range(16):
        port = _next_port()
        try:
            return rtpmidi.ports(name, port=port, **kw)
        except OSError:
            pass
    return rtpmidi.ports(name, port=_next_port(), **kw)


def _wait_until(cond, timeout_ms=2000, step_fn=None):
    deadline_steps = max(1, timeout_ms // 5)
    for _ in range(deadline_steps):
        if step_fn is not None:
            step_fn()
        if cond():
            return True
        _sleep_ms(5)
    return False


def _read_all_msgs(port):
    out = []
    while True:
        chunk = port.read()
        if not chunk:
            break
        i = 0
        while i < len(chunk):
            st = chunk[i]
            assert st >= 0x80, "expected status byte, got %02x" % st
            if st == 0xF0:
                end = chunk.index(b"\xf7", i) + 1
            else:
                end = i + 1 + midiports.message_length(st)
            out.append(chunk[i:end])
            i = end
    return out


def test_available_and_default_name():
    assert rtpmidi.available() is True
    assert rtpmidi.host_ports is rtpmidi.ports

    saved_boarddev = rtpmidi.boarddev
    try:
        class _FakeBoardDev:
            @staticmethod
            def name():
                return "carillon-test-board"

            @staticmethod
            def log(*args, **kwargs):
                pass

        rtpmidi.boarddev = _FakeBoardDev
        assert rtpmidi._default_name() == "carillon-test-board"

        def _name_fails():
            raise OSError("name unavailable")

        _FakeBoardDev.name = _name_fails
        fallback = rtpmidi._default_name()
        assert isinstance(fallback, str) and len(fallback) > 0
    finally:
        rtpmidi.boarddev = saved_boarddev


def test_applemidi_codec():
    pkt_in = rtpmidi.encode_invitation(b"IN", 0x11223344, 0x55667788, "Carillon")
    assert pkt_in[:4] == b"\xff\xffIN"
    dec_in = rtpmidi.decode_applemidi(pkt_in)
    assert dec_in == (b"IN", 2, 0x11223344, 0x55667788, "Carillon")

    pkt_ok = rtpmidi.encode_invitation(b"OK", 0x11223344, 0xAABBCCDD, "Host")
    assert rtpmidi.decode_applemidi(pkt_ok) == (b"OK", 2, 0x11223344, 0xAABBCCDD, "Host")

    pkt_by = rtpmidi.encode_invitation(b"BY", 0x11223344, 0xAABBCCDD)
    assert rtpmidi.decode_applemidi(pkt_by) == (b"BY", 2, 0x11223344, 0xAABBCCDD, "")

    ts1, ts2, ts3 = 123456789012, 123456789999, 123456790500
    pkt_ck = rtpmidi.encode_sync(0x12345678, 2, ts1, ts2, ts3)
    assert len(pkt_ck) == 36
    assert rtpmidi.decode_applemidi(pkt_ck) == (b"CK", 0x12345678, 2, ts1, ts2, ts3)

    pkt_rs = rtpmidi.encode_feedback(0x12345678, 4321)
    assert len(pkt_rs) == 12
    assert rtpmidi.decode_applemidi(pkt_rs) == (b"RS", 0x12345678, 4321)

    assert rtpmidi.decode_applemidi(b"\x80\x61\x00\x01") is None


def test_rfc6295_framing_running_status_deltas_and_sysex():
    # Short command section (B=0, len <= 15) + Z=1 delta varint + running status + realtime
    # First dt = 200 (varint 0x81 0x48), NoteOn 60,100, dt=50 (0x32), running status 64,90, dt=0, clock 0xF8
    midi_list = b"\x81\x48\x90\x3c\x64\x32\x40\x5a\x00\xf8"
    cmd_hdr = bytes((0x20 | len(midi_list),))  # B=0, J=0, Z=1, P=0
    rtp_hdr = struct.pack(">BBHII", 0x80, 0xE1, 7, 1000, 0xCAFEBABE)
    state = rtpmidi._RxPeerState()
    seq, ts, ssrc, items = rtpmidi.decode_rtp_midi(rtp_hdr + cmd_hdr + midi_list, state)
    assert (seq, ts, ssrc) == (7, 1000, 0xCAFEBABE)
    assert items == [
        (200, b"\x90\x3c\x64"),
        (50, b"\x90\x40\x5a"),
        (0, b"\xf8"),
    ]

    # Long command section (B=1, len > 15) with multi-message encode_rtp_midi
    msgs = [b"\x90\x3c\x64", b"\xb0\x07\x7f", b"\xf0\x7d\x01\x02\x03\x04\x05\x06\x07\x08\xf7"]
    pkt = rtpmidi.encode_rtp_midi(42, 5000, 0x1111, msgs, deltas=[10, 25, 300])
    assert pkt[12] & 0x80  # B=1
    assert pkt[12] & 0x20  # Z=1 (first delta > 0)
    _, _, _, dec = rtpmidi.decode_rtp_midi(pkt, rtpmidi._RxPeerState())
    assert dec == [(10, msgs[0]), (25, msgs[1]), (300, msgs[2])]

    # Segmented SysEx across 3 packets (0xF0..0xF4, 0xF7..0xF4, 0xF7..0xF7)
    peer = rtpmidi._RxPeerState()
    p1 = rtpmidi.encode_rtp_midi(1, 10, 1, [b"\xf0\x7d\x01\x02\xf4"])
    p2 = rtpmidi.encode_rtp_midi(2, 20, 1, [b"\xf7\x03\xf8\x04\xf4"])
    p3 = rtpmidi.encode_rtp_midi(3, 30, 1, [b"\xf7\x05\x06\xf7"])
    assert rtpmidi.decode_rtp_midi(p1, peer)[3] == []
    assert rtpmidi.decode_rtp_midi(p2, peer)[3] == [(0, b"\xf8")]
    assert rtpmidi.decode_rtp_midi(p3, peer)[3] == [(0, b"\xf0\x7d\x01\x02\x03\x04\x05\x06\xf7")]


def test_recovery_journal_heals_lost_packet():
    tx_j = rtpmidi._TxJournal()
    rx = rtpmidi._RxPeerState()

    # Packet 1: NoteOn(60, 100) + CC 64=127 -> LOST!
    j1 = tx_j.encode(1)
    assert j1 == b""
    tx_j.see(b"\x90\x3c\x64", 1)
    tx_j.see(b"\xb0\x40\x7f", 1)

    # Packet 2: NoteOn(64, 90) -> arrives at receiver with rx_seq=None and J=1!
    j2 = tx_j.encode(2)
    assert len(j2) > 0
    pkt2 = rtpmidi.encode_rtp_midi(2, 200, 0x99, [b"\x90\x40\x5a"], journal=j2)
    assert pkt2[12] & 0x40  # J=1
    tx_j.see(b"\x90\x40\x5a", 2)

    _, _, _, items2 = rtpmidi.decode_rtp_midi(pkt2, rx, apply_journal=True)
    rx.rx_seq = 2
    msgs2 = [m for _, m in items2]
    assert b"\xb0\x40\x7f" in msgs2
    assert b"\x90\x3c\x64" in msgs2
    assert b"\x90\x40\x5a" in msgs2

    # Packet 3: NoteOff(60, 0) -> LOST!
    tx_j.see(b"\x80\x3c\x00", 3)

    # Packet 4: NoteOn(67, 80) arrives -> gap (expected 3, got 4) heals NoteOff(60)!
    j4 = tx_j.encode(4)
    pkt4 = rtpmidi.encode_rtp_midi(4, 400, 0x99, [b"\x90\x43\x50"], journal=j4)
    tx_j.see(b"\x90\x43\x50", 4)
    _, _, _, items4 = rtpmidi.decode_rtp_midi(pkt4, rx, apply_journal=True)
    rx.rx_seq = 4
    msgs4 = [m for _, m in items4]
    assert b"\x80\x3c\x00" in msgs4
    assert b"\x90\x43\x50" in msgs4
    assert b"\x90\x40\x5a" not in msgs4  # already sounding, no duplicate NoteOn!

    # Packet 5: contiguous -> apply_journal=False -> zero duplicates
    j5 = tx_j.encode(5)
    pkt5 = rtpmidi.encode_rtp_midi(5, 500, 0x99, [b"\x90\x48\x70"], journal=j5)
    _, _, _, items5 = rtpmidi.decode_rtp_midi(pkt5, rx, apply_journal=False)
    assert [m for _, m in items5] == [b"\x90\x48\x70"]


def test_journal_decoder_handles_system_and_other_chapters():
    # Build synthetic journal with Y=1 (4-byte System Journal) + Chapter P (3B) + Chapter C (3B) + Chapter W (2B) + Chapter N (2B + 2B note)
    sys_j = bytes((0x00, 4, 0x00, 0x00))  # length=4
    ch_p = bytes((0x00, 0x05, 0x00))
    ch_c = bytes((0x00, 7, 120))  # 1 CC: CC 7 = 120
    ch_w = bytes((0x40, 0x00))
    ch_n = bytes((0x01, 0xF0, 62, 0x80 | 88))  # 1 note: note 62 vel 88, low=15 high=0 (no bitfield)
    ch_body = ch_p + ch_c + ch_w + ch_n
    ch_len = 3 + len(ch_body)
    ch_hdr = bytes(((0 << 3) | ((ch_len >> 8) & 0x03), ch_len & 0xFF, 0x80 | 0x40 | 0x10 | 0x08))
    j = struct.pack(">BH", 0x60, 10) + sys_j + ch_hdr + ch_body  # Y=1, A=1, TOTCHAN=0
    pkt = rtpmidi.encode_rtp_midi(12, 100, 0x77, [b"\x90\x3c\x64"], journal=j)
    peer = rtpmidi._RxPeerState()
    _, _, _, items = rtpmidi.decode_rtp_midi(pkt, peer, apply_journal=True)
    msgs = [m for _, m in items]
    assert msgs == [b"\xb0\x07\x78", b"\x90\x3e\x58", b"\x90\x3c\x64"]


def test_multi_peer_udp_session_and_ck_rs():
    host_in, host_out = _open_host("TestSynth", advertise=False)
    port = host_in.port
    c1_in, c1_out = rtpmidi.connect_ports("Client1", host="127.0.0.1", port=port, sync_ms=50)
    c2_in, c2_out = rtpmidi.connect_ports("Client2", host="127.0.0.1", port=port, sync_ms=50)
    try:
        def pump():
            host_in.any()
            c1_in.any()
            c2_in.any()

        ok = _wait_until(
            lambda: c1_in.state == "connected" and c2_in.state == "connected" and len(host_in.peers) == 2,
            timeout_ms=2000,
            step_fn=pump,
        )
        assert ok, "both clients did not connect: %s / %s / %r" % (c1_in.state, c2_in.state, host_in.peers)
        assert host_in.state == "connected"
        assert host_in.links == 2

        # Both clients send to host (merged input)
        c1_out.write(b"\x90\x3c\x64")
        c2_out.write(b"\x91\x40\x50")
        got_host = []
        assert _wait_until(
            lambda: (got_host.extend(_read_all_msgs(host_in)), len(got_host) >= 2)[1],
            timeout_ms=1500,
            step_fn=pump,
        )
        assert b"\x90\x3c\x64" in got_host and b"\x91\x40\x50" in got_host
        stamps = [host_in.take_timestamp(), host_in.take_timestamp(), host_in.take_timestamp()]
        assert stamps[0] is not None and stamps[1] is not None and stamps[2] is None

        # Verify RS feedback sequence updates on host after client receives packets
        sysex = b"\xf0\x7d" + bytes(range(1, 25)) + b"\xf7"
        host_out.write(b"\xb0\x01\x40" + sysex)
        got_c1 = []
        got_c2 = []
        assert _wait_until(
            lambda: (got_c1.extend(_read_all_msgs(c1_in)), got_c2.extend(_read_all_msgs(c2_in)), len(got_c1) >= 2 and len(got_c2) >= 2)[2],
            timeout_ms=1500,
            step_fn=pump,
        )
        assert got_c1 == [b"\xb0\x01\x40", sysex]
        assert got_c2 == [b"\xb0\x01\x40", sysex]

        # Wait briefly so RS_INTERVAL_MS elapses and host records feedback_seq from peers
        _sleep_ms(60)
        assert _wait_until(
            lambda: all(p.feedback_seq is not None for p in host_in._peers.values()),
            timeout_ms=1500,
            step_fn=pump,
        )

        # Test readinto preserves whole-message boundary
        c1_out.write(b"\x90\x43\x60\x80\x43\x00")
        buf = bytearray(4)  # only fits 1st 3-byte message, not 2nd
        assert _wait_until(lambda: host_in.any() >= 6, timeout_ms=1500, step_fn=pump)
        n1 = host_in.readinto(buf)
        assert n1 == 3 and bytes(buf[:3]) == b"\x90\x43\x60"
        n2 = host_in.readinto(buf)
        assert n2 == 3 and bytes(buf[:3]) == b"\x80\x43\x00"
    finally:
        c1_out.close()
        c2_out.close()
        host_out.close()


def test_peer_by_and_timeout_release_held_notes():
    host_in, host_out = _open_host("ReleaseHost", advertise=False, peer_timeout_ms=350)
    port = host_in.port
    # Write with 0 peers does not raise and counts dropped
    assert host_out.write(b"\x90\x3c\x64") == 3
    assert host_in.dropped >= 1
    c1_in, c1_out = rtpmidi.connect_ports("ByPeer", host="127.0.0.1", port=port, sync_ms=5000)
    c2_in, c2_out = rtpmidi.connect_ports("TimeoutPeer", host="127.0.0.1", port=port, sync_ms=5000)
    try:
        def pump():
            host_in.any()
            c1_in.any()
            c2_in.any()

        assert _wait_until(
            lambda: c1_in.state == "connected" and c2_in.state == "connected" and len(host_in.peers) == 2,
            timeout_ms=2000,
            step_fn=pump,
        )

        # c1 holds note 60 and sustain pedal, c2 holds note 64
        c1_out.write(b"\x90\x3c\x64\xb0\x40\x7f")
        c2_out.write(b"\x92\x40\x50")
        got = []
        assert _wait_until(
            lambda: (got.extend(_read_all_msgs(host_in)), len(got) >= 3)[1],
            timeout_ms=1500,
            step_fn=pump,
        )

        # c1 sends BY via close()
        c1_in.close()
        released = []
        assert _wait_until(
            lambda: (released.extend(_read_all_msgs(host_in)), len(released) >= 2)[1],
            timeout_ms=1500,
            step_fn=host_in.any,
        )
        assert b"\x80\x3c\x00" in released and b"\xb0\x40\x00" in released

        # Stop pumping c2 so it times out after 350ms without CK
        _sleep_ms(400)
        released2 = []
        assert _wait_until(
            lambda: (released2.extend(_read_all_msgs(host_in)), len(released2) >= 1)[1],
            timeout_ms=1000,
            step_fn=host_in.any,
        )
        assert b"\x82\x40\x00" in released2
        assert host_in.state == "listening"
        assert len(host_in.peers) == 0
    finally:
        c1_in.close()
        c2_in.close()
        host_out.close()


def test_discover_and_auto_reconnect():
    # Mock mdns module for deterministic discover() test
    saved_mdns = sys.modules.get("mdns")
    port = _next_port()

    class _Svc:
        def __init__(self, instance_name, ipv4_address, p):
            self.instance_name = instance_name
            self.ipv4_address = ipv4_address
            self.port = p

    class _FakeServer:
        def __init__(self, iface):
            self.instance_name = ""

        def advertise_service(self, **kw):
            pass

        def find(self, *, service_type, protocol, timeout=1):
            assert service_type == "_apple-midi" and protocol == "_udp"
            return (
                _Svc(rtpmidi._default_name(), "127.0.0.1", 5999),  # self, should be ignored by connect_ports
                _Svc("OtherDevice", "127.0.0.1", 5998),
                _Svc("Carillon-Target", "127.0.0.1", port),
            )

        def deinit(self):
            pass

    class _FakeMdns:
        Server = _FakeServer

    try:
        sys.modules["mdns"] = _FakeMdns
        found = rtpmidi.discover(timeout_ms=100)
        assert ("Carillon-Target", "127.0.0.1", port) in found
    finally:
        if saved_mdns is None:
            sys.modules.pop("mdns", None)
        else:
            sys.modules["mdns"] = saved_mdns

    # Test connect_ports(name="target", host=None) ignoring self and auto-reconnecting after host reset
    calls = [0]
    host_in, host_out = _open_host("Carillon-Target", advertise=False)
    port = host_in.port
    advertised = [(rtpmidi._default_name(), "127.0.0.1", port + 20), ("Carillon-Target", "127.0.0.1", port)]

    def fake_discover(_timeout_ms):
        calls[0] += 1
        return tuple(advertised)

    c_in, c_out = rtpmidi.connect_ports(
        "target",
        discover_interval_ms=20,
        discover_timeout_ms=10,
        discover_fn=fake_discover,
    )
    host2_in = None
    try:
        def pump():
            if not host_in._closed:
                host_in.any()
            if host2_in is not None:
                host2_in.any()
            c_in.any()

        assert _wait_until(lambda: c_in.state == "connected", timeout_ms=2000, step_fn=pump)
        assert c_in.links == 1

        # Host closes (sends BY) -> client drops back to discovering, then reconnects when host2 starts
        advertised.clear()
        host_out.close()
        assert _wait_until(lambda: c_in.state == "discovering", timeout_ms=1500, step_fn=c_in.any)

        host2_in, host2_out = rtpmidi.ports("Carillon-Target", port=port, advertise=False)
        advertised.append(("Carillon-Target", "127.0.0.1", port))
        assert _wait_until(lambda: c_in.state == "connected" and c_in.links == 2, timeout_ms=2000, step_fn=pump)
        c_out.write(b"\x90\x45\x7f")
        assert _wait_until(lambda: host2_in.any() == 3, timeout_ms=1500, step_fn=pump)
        assert host2_in.read() == b"\x90\x45\x7f"
    finally:
        c_out.close()
        host_out.close()
        if host2_in is not None:
            host2_in.close()


def test_onboard_endpoints_registration():
    import endpointkit
    from midiports import endpoints

    saved_hosts = onboard.HOSTS
    saved_usb = onboard._usb_possible
    saved_ble = onboard._ble_possible
    saved_net = sys.modules.get("network")
    saved_bp = sys.modules.get("board_peripherals")
    saved_backend = endpoints._backend
    endpoints._providers.clear()

    class _FakeNetwork:
        pass

    class _FakePeripherals:
        PERIPHERALS = ()

    try:
        onboard.HOSTS = ()
        onboard._usb_possible = lambda: False
        onboard._ble_possible = lambda: False
        sys.modules["board_peripherals"] = _FakePeripherals

        # Without network module: not listed
        sys.modules.pop("network", None)
        assert onboard.links() == []

        # With network module: Network (RTP-MIDI) listed
        sys.modules["network"] = _FakeNetwork
        links = onboard.links()
        assert len(links) == 1
        assert links[0].label == "Network (RTP-MIDI)"

        # Register in endpointkit
        reg = endpointkit.Registry()
        endpoints._backend = lambda: None
        endpoints.register(reg)
        from midiports import rtpsessions

        find = ["rtpsessions-midi-in:allow"] if rtpsessions.possible() else []
        assert [ep.id for ep in reg.endpoints("midi.in")] == ["rtpmidi-midi-in:0"] + find
        assert [ep.id for ep in reg.endpoints("midi.out")] == ["rtpmidi-midi-out:0"] + [i.replace("-in", "-out") for i in find]
        assert reg.find("rtpmidi-midi-in:0").label == "Network (RTP-MIDI)"
    finally:
        endpoints._providers.clear()
        endpoints._backend = saved_backend
        onboard.HOSTS = saved_hosts
        onboard._usb_possible = saved_usb
        onboard._ble_possible = saved_ble
        if saved_net is None:
            sys.modules.pop("network", None)
        else:
            sys.modules["network"] = saved_net
        if saved_bp is None:
            sys.modules.pop("board_peripherals", None)
        else:
            sys.modules["board_peripherals"] = saved_bp


def test_intra_packet_timestamps_preserved():
    host_in, host_out = _open_host("StampHost", advertise=False)
    port = host_in.port
    c_in, c_out = rtpmidi.connect_ports("StampClient", host="127.0.0.1", port=port)
    try:
        def pump():
            host_in.any()
            c_in.any()

        assert _wait_until(lambda: c_in.state == "connected", timeout_ms=2000, step_fn=pump)
        pkt = rtpmidi.encode_rtp_midi(
            1,
            1000,
            c_in.ssrc,
            [b"\x90\x3c\x64", b"\x80\x3c\x00"],
            deltas=[0, 200],  # 20,000 us apart
        )
        c_in._send(c_in._data_sock, pkt, ("127.0.0.1", port + 1))
        msgs = []
        assert _wait_until(
            lambda: (msgs.extend(_read_all_msgs(host_in)), len(msgs) >= 2)[1],
            timeout_ms=1500,
            step_fn=pump,
        )
        t0 = host_in.take_timestamp()
        t1 = host_in.take_timestamp()
        assert t0 is not None and t1 is not None
        assert midiports.ticks_diff(t1, t0) == 20000
    finally:
        c_out.close()
        host_out.close()


def _run_all():
    tests = [
        test_available_and_default_name,
        test_applemidi_codec,
        test_rfc6295_framing_running_status_deltas_and_sysex,
        test_recovery_journal_heals_lost_packet,
        test_journal_decoder_handles_system_and_other_chapters,
        test_multi_peer_udp_session_and_ck_rs,
        test_peer_by_and_timeout_release_held_notes,
        test_discover_and_auto_reconnect,
        test_onboard_endpoints_registration,
        test_intra_packet_timestamps_preserved,
    ]
    passed = 0
    failed = 0
    for fn in tests:
        try:
            fn()
            passed += 1
            print("PASS", fn.__name__)
        except Exception as exc:
            failed += 1
            print("FAIL", fn.__name__, type(exc).__name__, exc)
            if hasattr(sys, "print_exception"):
                sys.print_exception(exc)
    print("%d passed, %d failed (%s)" % (passed, failed, sys.implementation.name))
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(_run_all())
