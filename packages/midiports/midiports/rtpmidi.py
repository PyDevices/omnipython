# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""MIDI over UDP networks using AppleMIDI / RTP-MIDI (RFC 6295).

Both server/host mode (advertising ``_apple-midi._udp`` over mDNS and accepting
multiple simultaneous peers) and client/initiator mode (discovering a host by
mDNS or connecting directly by IP) implement the ``midiports`` contract::

    from midiports import rtpmidi

    if rtpmidi.available():
        midi_in, midi_out = rtpmidi.ports("MySynth")
        midi_in, midi_out = rtpmidi.connect_ports(host="192.168.1.50")

``ports`` (also aliased as ``host_ports``) opens non-blocking UDP control and
data sockets on ``port`` and ``port + 1`` (default 5004 / 5005) and advertises
the session over mDNS when ``advertise=True``. ``connect_ports`` discovers a
session by mDNS when ``host is None``, completes the AppleMIDI ``IN``/``OK``
handshake on both ports, exchanges ``CK`` clock-sync packets, and reconnects
automatically if the peer leaves or times out.

Incoming packets are decoded into whole MIDI messages (running status expanded,
segmented SysEx reassembled, intra-packet delta times preserved in
``take_timestamp()``). When a peer sends ``BY`` or times out with notes still
sounding, the input synthesizes Note-Off and sustain-release messages so no
notes hang. Outgoing writes fan out RFC 6295 packets with an optional
lightweight Recovery Journal (Chapter C controllers and Chapter N notes) so a
single lost UDP packet heals on the next packet.
"""

import boarddev

import os
import struct
import sys
import time

from . import INOUT, PortIn, PortOut, Stamps, _count, _stamp, ticks_us
from . import ticks_add as _ticks_add

DEFAULT_PORT = 5004
SERVICE_TYPE = "_apple-midi"
PROTOCOL = "_udp"
QUEUE_LIMIT = 256
SYNC_MS = 5000
PEER_TIMEOUT_MS = 30000
INVITE_RETRY_MS = 500
DISCOVER_INTERVAL_MS = 2000
DISCOVER_TIMEOUT_MS = 200
RS_INTERVAL_MS = 500
MDNS_RETRY_MS = 5000

_JOURNAL_WINDOW = 8
_MAX_MIDI_LIST = 1200

_VOICE_LEN = {0x8: 2, 0x9: 2, 0xA: 2, 0xB: 2, 0xC: 1, 0xD: 1, 0xE: 2}
_COMMON_LEN = {0xF1: 1, 0xF2: 2, 0xF3: 1, 0xF6: 0}

_AGAIN_ERRNOS = (11, 35, 110, 10035)
try:
    import errno as _errno

    _AGAIN_ERRNOS = tuple(
        set(
            _AGAIN_ERRNOS
            + tuple(
                getattr(_errno, n)
                for n in ("EAGAIN", "EWOULDBLOCK", "WSAEWOUDBLOCK", "ETIMEDOUT")
                if hasattr(_errno, n)
            )
        )
    )
except ImportError:
    pass


if hasattr(time, "ticks_ms"):
    _ticks_ms = time.ticks_ms
    _ms_since = time.ticks_diff
else:

    def _ticks_ms():
        return int(time.monotonic() * 1000)

    def _ms_since(end, start):
        return end - start


if hasattr(time, "ticks_us"):
    from . import ticks_diff as _ticks_diff

    _last_us = ticks_us()
    _total_us = 0

    def _now_100us():
        global _last_us, _total_us
        now = ticks_us()
        delta = _ticks_diff(now, _last_us)
        if delta > 0:
            _total_us += delta
            _last_us = now
        return _total_us // 100

elif hasattr(time, "monotonic_ns"):

    def _now_100us():
        return time.monotonic_ns() // 100_000

else:

    def _now_100us():
        return int(time.monotonic() * 10_000)


_pool_cache = []
_shared_mdns = None
_shared_mdns_refs = 0


def _is_again(err):
    if isinstance(err, OSError):
        code = err.errno if hasattr(err, "errno") else (err.args[0] if err.args else None)
        return code in _AGAIN_ERRNOS
    return False


def _rand32():
    try:
        return struct.unpack(">I", os.urandom(4))[0]
    except Exception:
        import random

        return random.getrandbits(32)


def _default_name():
    try:
        return boarddev.name()
    except Exception as exc:
        boarddev.log("midiports.rtpmidi", "Reading the RTP-MIDI session name failed.", exc, quiet=True)
    try:
        import socket

        host = socket.gethostname()
        if host:
            return host.split(".")[0]
    except (ImportError, AttributeError, OSError):
        pass
    return "OmniPython"


def available():
    """True when UDP sockets can be opened on this runtime, without starting Wi-Fi or mDNS."""
    if sys.platform in ("webassembly", "emscripten"):
        return False
    try:
        import socket

        return hasattr(socket, "AF_INET") and hasattr(socket, "SOCK_DGRAM")
    except ImportError:
        pass
    try:
        import socketpool
        import wifi

        return hasattr(wifi, "radio") and hasattr(socketpool, "SocketPool")
    except ImportError:
        return False


def _socket_pool():
    try:
        import socket

        return socket
    except ImportError:
        pass
    if not _pool_cache:
        import socketpool
        import wifi

        _pool_cache.append(socketpool.SocketPool(wifi.radio))
    return _pool_cache[0]


def _sockaddr(pool, host, port):
    return pool.getaddrinfo(host, port)[0][-1]


def _parse_addr(addr):
    if isinstance(addr, tuple):
        return str(addr[0]), int(addr[1])
    if isinstance(addr, (bytes, bytearray)) and len(addr) >= 8:
        ip = "%d.%d.%d.%d" % (addr[4], addr[5], addr[6], addr[7])
        port = (addr[2] << 8) | addr[3]
        return ip, port
    raise ValueError("unsupported socket address: %r" % (addr,))


def _set_nonblocking(sock):
    if hasattr(sock, "setblocking"):
        sock.setblocking(False)
    else:
        sock.settimeout(0)


def _make_udp_socket(pool, port):
    sock = pool.socket(pool.AF_INET, pool.SOCK_DGRAM)
    try:
        if sys.platform != "win32" and hasattr(pool, "SOL_SOCKET") and hasattr(pool, "SO_REUSEADDR"):
            try:
                sock.setsockopt(pool.SOL_SOCKET, pool.SO_REUSEADDR, 1)
            except OSError:
                pass
        sock.bind(_sockaddr(pool, "0.0.0.0", port))
        _set_nonblocking(sock)
        return sock
    except BaseException:
        sock.close()
        raise


def _bind_pair(pool, port):
    if port != 0:
        ctrl = _make_udp_socket(pool, port)
        try:
            data = _make_udp_socket(pool, port + 1)
        except BaseException:
            ctrl.close()
            raise
        return ctrl, data, port, port + 1
    for _ in range(16):
        ctrl = _make_udp_socket(pool, 0)
        try:
            if not hasattr(ctrl, "getsockname"):
                raise OSError("ephemeral port=0 requires getsockname(); pass an explicit port")
            _, ctrl_port = _parse_addr(ctrl.getsockname())
            data = _make_udp_socket(pool, ctrl_port + 1)
            return ctrl, data, ctrl_port, ctrl_port + 1
        except OSError:
            ctrl.close()
    raise OSError("could not bind adjacent UDP control/data ports")


def _recv_dgram(sock, buf):
    if hasattr(sock, "recvfrom_into"):
        n, addr = sock.recvfrom_into(buf)
        return bytes(buf[:n]), _parse_addr(addr)
    data, addr = sock.recvfrom(len(buf))
    return data, _parse_addr(addr)


def _new_mdns_server():
    import mdns

    if sys.implementation.name == "circuitpython":
        import wifi

        return mdns.Server(wifi.radio)
    return mdns.Server(None)


def _acquire_mdns(name, port):
    global _shared_mdns, _shared_mdns_refs
    if _shared_mdns is None:
        server = _new_mdns_server()
        try:
            server.instance_name = name
            server.advertise_service(service_type=SERVICE_TYPE, protocol=PROTOCOL, port=port)
        except BaseException:
            server.deinit()
            raise
        _shared_mdns = server
    else:
        _shared_mdns.instance_name = name
        _shared_mdns.advertise_service(service_type=SERVICE_TYPE, protocol=PROTOCOL, port=port)
    _shared_mdns_refs += 1
    return _shared_mdns


def _release_mdns(server):
    global _shared_mdns, _shared_mdns_refs
    if server is None:
        return
    if server is _shared_mdns:
        _shared_mdns_refs -= 1
        if _shared_mdns_refs <= 0:
            _shared_mdns_refs = 0
            _shared_mdns = None
            try:
                server.deinit()
            except Exception as exc:
                boarddev.log("midiports.rtpmidi", "Releasing the MIDI session's mDNS server failed.", exc, quiet=True)


def discover(timeout_ms=1000):
    """Discover ``_apple-midi._udp`` services on the local network.

    Returns a tuple of ``(name, ip, port)`` tuples. Returns ``()`` when
    ``mdns`` is unavailable or no responders answer.
    """
    timeout_s = max(0.0, timeout_ms / 1000.0)
    server = _shared_mdns
    own = False
    if server is None:
        try:
            server = _new_mdns_server()
            own = True
        except (ImportError, OSError, RuntimeError):
            return ()
    try:
        found = []
        for s in server.find(service_type=SERVICE_TYPE, protocol=PROTOCOL, timeout=timeout_s):
            if s.ipv4_address is None or not s.port:
                continue
            found.append((str(s.instance_name), str(s.ipv4_address), int(s.port)))
        return tuple(found)
    except (OSError, RuntimeError) as exc:
        boarddev.log("midiports.rtpmidi", "Looking up MIDI sessions over mDNS failed.", exc, quiet=True)
        return ()
    finally:
        if own:
            try:
                server.deinit()
            except Exception as exc:
                boarddev.log("midiports.rtpmidi", "Releasing the discovery mDNS server failed.", exc, quiet=True)


# -- AppleMIDI session protocol ----------------------------------------------


def encode_invitation(cmd, token, ssrc, name="", version=2):
    """Encode an AppleMIDI ``IN``, ``OK``, ``NO`` or ``BY`` packet."""
    raw_name = name.encode("utf-8") if isinstance(name, str) else bytes(name)
    if cmd == b"BY":
        return b"\xff\xffBY" + struct.pack(">III", version, token & 0xFFFFFFFF, ssrc & 0xFFFFFFFF)
    return b"\xff\xff" + cmd + struct.pack(">III", version, token & 0xFFFFFFFF, ssrc & 0xFFFFFFFF) + raw_name + b"\x00"


def encode_sync(ssrc, count, ts1, ts2=0, ts3=0):
    """Encode an AppleMIDI ``CK`` clock-synchronization packet."""
    return b"\xff\xffCK" + struct.pack(">IB3xQQQ", ssrc & 0xFFFFFFFF, count & 0xFF, ts1, ts2, ts3)


def encode_feedback(ssrc, seq):
    """Encode an AppleMIDI ``RS`` receiver-feedback packet."""
    return b"\xff\xffRS" + struct.pack(">IH2x", ssrc & 0xFFFFFFFF, seq & 0xFFFF)


def decode_applemidi(data):
    """Decode an AppleMIDI control packet, or ``None`` if not a valid control packet."""
    if len(data) < 4 or data[0] != 0xFF or data[1] != 0xFF:
        return None
    cmd = bytes(data[2:4])
    if cmd in (b"IN", b"OK", b"NO", b"BY"):
        if len(data) < 16:
            return None
        version, token, ssrc = struct.unpack_from(">III", data, 4)
        name_raw = bytes(data[16:])
        nul = name_raw.find(b"\x00")
        if nul >= 0:
            name_raw = name_raw[:nul]
        name = name_raw.decode("utf-8", "replace")
        return (cmd, version, token, ssrc, name)
    if cmd == b"CK":
        if len(data) < 36:
            return None
        ssrc, count, ts1, ts2, ts3 = struct.unpack_from(">IB3xQQQ", data, 4)
        return (cmd, ssrc, count, ts1, ts2, ts3)
    if cmd == b"RS":
        if len(data) < 12:
            return None
        ssrc, seq = struct.unpack_from(">IH2x", data, 4)
        return (cmd, ssrc, seq)
    return None


# -- RFC 6295 framing & recovery journal -------------------------------------


def _encode_varint(dt):
    if dt <= 0:
        return b"\x00"
    parts = [dt & 0x7F]
    dt >>= 7
    while dt:
        parts.append((dt & 0x7F) | 0x80)
        dt >>= 7
    parts.reverse()
    return bytes(parts)


def _decode_varint(data, pos, end):
    val = 0
    for _ in range(4):
        if pos >= end:
            break
        b = data[pos]
        pos += 1
        val = (val << 7) | (b & 0x7F)
        if not (b & 0x80):
            break
    return val, pos


class _Held:
    """Notes currently sounding and sustain-pedal channels for one peer."""

    def __init__(self):
        self.notes = bytearray(16 * 16)
        self.pedal = 0

    def see(self, msg):
        status = msg[0]
        kind = status & 0xF0
        ch = status & 0x0F
        if kind == 0x90 and len(msg) == 3:
            i = ch * 16 + (msg[1] >> 3)
            bit = 1 << (msg[1] & 7)
            if msg[2]:
                self.notes[i] |= bit
            else:
                self.notes[i] &= ~bit & 0xFF
        elif kind == 0x80 and len(msg) == 3:
            self.notes[ch * 16 + (msg[1] >> 3)] &= ~(1 << (msg[1] & 7)) & 0xFF
        elif kind == 0xB0 and len(msg) == 3:
            if msg[1] == 64:
                if msg[2] >= 64:
                    self.pedal |= 1 << ch
                else:
                    self.pedal &= ~(1 << ch)
            elif msg[1] in (120, 123):
                for i in range(ch * 16, ch * 16 + 16):
                    self.notes[i] = 0

    def release(self):
        out = []
        notes = self.notes
        for ch in range(16):
            for i in range(16):
                bits = notes[ch * 16 + i]
                if bits:
                    for b in range(8):
                        if bits & (1 << b):
                            out.append(bytes((0x80 | ch, i * 8 + b, 0)))
                    notes[ch * 16 + i] = 0
            if self.pedal & (1 << ch):
                out.append(bytes((0xB0 | ch, 64, 0)))
        self.pedal = 0
        return out


class _TxJournal:
    """Lightweight RFC 6295 Recovery Journal (Chapter C + Chapter N) for outgoing packets."""

    def __init__(self):
        self.notes_on = [{} for _ in range(16)]   # ch -> {note: vel}
        self.notes_off = [{} for _ in range(16)]  # ch -> {note: seq}
        self.ccs = [{} for _ in range(16)]        # ch -> {cc: (val, seq)}

    def _keep(self, event_seq, cur_seq, feedback_seq):
        age = (cur_seq - event_seq) & 0xFFFF
        if age > _JOURNAL_WINDOW:
            return False
        if feedback_seq is not None:
            diff = (event_seq - feedback_seq) & 0xFFFF
            if diff == 0 or diff > 32768:
                return False
        return True

    def encode(self, cur_seq, feedback_seq=None):
        """Encode the journal representing state before ``cur_seq``."""
        chan_chunks = []
        for ch in range(16):
            on_map = self.notes_on[ch]
            off_map = self.notes_off[ch]
            cc_map = self.ccs[ch]
            for note in list(off_map):
                if not self._keep(off_map[note], cur_seq, feedback_seq):
                    del off_map[note]
            for cc in list(cc_map):
                if not self._keep(cc_map[cc][1], cur_seq, feedback_seq):
                    del cc_map[cc]
            has_c = bool(cc_map)
            has_n = bool(on_map or off_map)
            if not has_c and not has_n:
                continue
            body = bytearray()
            if has_c:
                cc_items = sorted(cc_map.items())[:128]
                body.append(len(cc_items) - 1)
                for cc, (val, _) in cc_items:
                    body.append(cc & 0x7F)
                    body.append(val & 0x7F)
            if has_n:
                on_items = sorted(on_map.items())[:127]
                bitfield = bytearray(16)
                low = 16
                high = -1
                for note in off_map:
                    oct_idx = note >> 3
                    bitfield[oct_idx] |= 0x80 >> (note & 7)
                    if oct_idx < low:
                        low = oct_idx
                    if oct_idx > high:
                        high = oct_idx
                if high < 0:
                    low, high = 15, 0
                body.append(len(on_items) & 0x7F)
                body.append(((low & 0x0F) << 4) | (high & 0x0F))
                for note, vel in on_items:
                    body.append(note & 0x7F)
                    body.append(0x80 | (vel & 0x7F))
                if low <= high:
                    body.extend(bitfield[low : high + 1])
            total_len = 3 + len(body)
            hdr0 = ((ch & 0x0F) << 3) | ((total_len >> 8) & 0x03)
            hdr1 = total_len & 0xFF
            hdr2 = (0x40 if has_c else 0) | (0x08 if has_n else 0)
            chan_chunks.append(bytes((hdr0, hdr1, hdr2)) + bytes(body))
        if not chan_chunks:
            return b""
        checkpoint = (cur_seq - 1) & 0xFFFF if feedback_seq is None else (feedback_seq & 0xFFFF)
        j_hdr = struct.pack(">BH", 0x20 | ((len(chan_chunks) - 1) & 0x0F), checkpoint)
        return j_hdr + b"".join(chan_chunks)

    def see(self, msg, seq):
        if not msg:
            return
        status = msg[0]
        kind = status & 0xF0
        ch = status & 0x0F
        if kind == 0x90 and len(msg) == 3:
            note, vel = msg[1] & 0x7F, msg[2] & 0x7F
            if vel > 0:
                self.notes_on[ch][note] = vel
                self.notes_off[ch].pop(note, None)
            else:
                self.notes_on[ch].pop(note, None)
                self.notes_off[ch][note] = seq
        elif kind == 0x80 and len(msg) == 3:
            note = msg[1] & 0x7F
            self.notes_on[ch].pop(note, None)
            self.notes_off[ch][note] = seq
        elif kind == 0xB0 and len(msg) == 3:
            cc, val = msg[1] & 0x7F, msg[2] & 0x7F
            if cc in (120, 123):
                for note in list(self.notes_on[ch]):
                    self.notes_off[ch][note] = seq
                self.notes_on[ch].clear()
            else:
                self.ccs[ch][cc] = (val, seq)


class _RxPeerState:
    """Per-peer decode state: running status, segmented SysEx, active notes/CCs."""

    def __init__(self):
        self.rx_seq = None
        self.rx_running_status = 0
        self.rx_sysex = None
        self.rx_notes = [{} for _ in range(16)]
        self.rx_cc = [{} for _ in range(16)]
        self.held = _Held()

    def see(self, msg):
        if not msg:
            return
        self.held.see(msg)
        status = msg[0]
        kind = status & 0xF0
        ch = status & 0x0F
        if kind == 0x90 and len(msg) == 3:
            note, vel = msg[1] & 0x7F, msg[2] & 0x7F
            if vel > 0:
                self.rx_notes[ch][note] = vel
            else:
                self.rx_notes[ch].pop(note, None)
        elif kind == 0x80 and len(msg) == 3:
            self.rx_notes[ch].pop(msg[1] & 0x7F, None)
        elif kind == 0xB0 and len(msg) == 3:
            cc, val = msg[1] & 0x7F, msg[2] & 0x7F
            if cc in (120, 123):
                self.rx_notes[ch].clear()
            else:
                self.rx_cc[ch][cc] = val


def _decode_journal(data, pos, end, peer_state):
    """Parse an RFC 6295 Recovery Journal and synthesize missing Chapter C/N events."""
    recovered = []
    if pos + 3 > end:
        return recovered, end
    hdr0 = data[pos]
    pos += 3  # skip 1-byte flags + 2-byte checkpoint_seq
    has_sys = bool(hdr0 & 0x40)
    has_chan = bool(hdr0 & 0x20)
    totchan = (hdr0 & 0x0F) + 1 if has_chan else 0
    if has_sys:
        if pos + 2 > end:
            return recovered, end
        sys_len = ((data[pos] & 0x03) << 8) | data[pos + 1]
        pos = min(end, pos + max(2, sys_len))
    for _ in range(totchan):
        if pos + 3 > end:
            break
        ch_b0 = data[pos]
        ch_b1 = data[pos + 1]
        chapters = data[pos + 2]
        ch = (ch_b0 >> 3) & 0x0F
        ch_len = ((ch_b0 & 0x03) << 8) | ch_b1
        ch_end = min(end, pos + max(3, ch_len))
        p = pos + 3
        if chapters & 0x80:  # Chapter P (3 bytes)
            p += 3
        if (chapters & 0x40) and p < ch_end:  # Chapter C
            c_hdr = data[p]
            p += 1
            count = (c_hdr & 0x7F) + 1
            for _ in range(count):
                if p + 2 > ch_end:
                    break
                cc_num = data[p] & 0x7F
                cc_b2 = data[p + 1]
                p += 2
                if not (cc_b2 & 0x80):
                    val = cc_b2 & 0x7F
                    if peer_state is None or peer_state.rx_cc[ch].get(cc_num) != val:
                        msg = bytes((0xB0 | ch, cc_num, val))
                        recovered.append((0, msg))
                        if peer_state is not None:
                            peer_state.see(msg)
        if not (chapters & 0x20):  # no Chapter M before W/N
            if chapters & 0x10:  # Chapter W (2 bytes)
                p += 2
            if (chapters & 0x08) and p + 2 <= ch_end:  # Chapter N
                n_hdr0 = data[p]
                n_hdr1 = data[p + 1]
                p += 2
                n_on = n_hdr0 & 0x7F
                low = (n_hdr1 >> 4) & 0x0F
                high = n_hdr1 & 0x0F
                for _ in range(n_on):
                    if p + 2 > ch_end:
                        break
                    note = data[p] & 0x7F
                    vel = data[p + 1] & 0x7F
                    p += 2
                    if vel > 0 and (peer_state is None or note not in peer_state.rx_notes[ch]):
                        msg = bytes((0x90 | ch, note, vel))
                        recovered.append((0, msg))
                        if peer_state is not None:
                            peer_state.see(msg)
                if low <= high:
                    for oct_idx in range(low, high + 1):
                        if p >= ch_end:
                            break
                        bits = data[p]
                        p += 1
                        if bits:
                            for bit in range(8):
                                if bits & (0x80 >> bit):
                                    note = (oct_idx << 3) | bit
                                    if peer_state is not None and note in peer_state.rx_notes[ch]:
                                        msg = bytes((0x80 | ch, note, 0))
                                        recovered.append((0, msg))
                                        peer_state.see(msg)
        pos = ch_end
    return recovered, pos


def encode_rtp_midi(seq, ts, ssrc, messages, *, journal=b"", deltas=None):
    """Encode an RFC 6295 RTP-MIDI packet from whole MIDI messages."""
    midi_list = bytearray()
    first_dt = 0
    for idx, msg in enumerate(messages):
        dt = deltas[idx] if deltas is not None else 0
        if idx == 0:
            first_dt = dt
            if dt > 0:
                midi_list.extend(_encode_varint(dt))
        else:
            midi_list.extend(_encode_varint(dt))
        midi_list.extend(msg)
    length = len(midi_list)
    big = length > 15
    has_j = bool(journal)
    has_z = first_dt > 0
    flags = (0x80 if big else 0) | (0x40 if has_j else 0) | (0x20 if has_z else 0)
    if big:
        cmd_hdr = bytes((flags | ((length >> 8) & 0x0F), length & 0xFF))
    else:
        cmd_hdr = bytes((flags | (length & 0x0F),))
    pt = 0xE1 if length else 0x61  # M=1 when MIDI commands are present
    rtp_hdr = struct.pack(">BBHII", 0x80, pt, seq & 0xFFFF, ts & 0xFFFFFFFF, ssrc & 0xFFFFFFFF)
    return rtp_hdr + cmd_hdr + bytes(midi_list) + bytes(journal)


def decode_rtp_midi(data, peer_state=None, *, apply_journal=False):
    """Decode an RFC 6295 RTP-MIDI packet.

    Returns ``(seq, ts, ssrc, items)`` where ``items`` is a list of
    ``(delta_100us, msg_bytes)``, or ``None`` if ``data`` is not an RTP-MIDI
    packet.
    """
    n = len(data)
    if n < 13 or (data[0] & 0xC0) != 0x80 or (data[1] & 0x7F) != 0x61:
        return None
    cc = data[0] & 0x0F
    pos = 12 + cc * 4
    if data[0] & 0x10:  # RTP header extension
        if pos + 4 > n:
            return None
        ext_words = struct.unpack_from(">H", data, pos + 2)[0]
        pos += 4 + ext_words * 4
    if pos >= n:
        return None
    seq, ts, ssrc = struct.unpack_from(">HII", data, 2)
    b0 = data[pos]
    pos += 1
    big = bool(b0 & 0x80)
    has_j = bool(b0 & 0x40)
    has_z = bool(b0 & 0x20)
    phantom = bool(b0 & 0x10)
    if big:
        if pos >= n:
            return None
        cmd_len = ((b0 & 0x0F) << 8) | data[pos]
        pos += 1
    else:
        cmd_len = b0 & 0x0F
    list_start = pos
    list_end = min(n, list_start + cmd_len)

    items = []
    if has_j and apply_journal and list_end < n:
        recovered, _ = _decode_journal(data, list_end, n, peer_state)
        items.extend(recovered)

    running_status = peer_state.rx_running_status if (phantom and peer_state is not None) else 0
    sysex = peer_state.rx_sysex if peer_state is not None else None
    p = list_start
    while p < list_end:
        if p > list_start or has_z:
            dt, p = _decode_varint(data, p, list_end)
        else:
            dt = 0
        if p >= list_end:
            break
        b = data[p]
        if b >= 0xF8:
            p += 1
            msg = bytes((b,))
            items.append((dt, msg))
            continue
        if b == 0xF0 or (b == 0xF7 and sysex is not None):
            if b == 0xF0:
                running_status = 0
                sysex = bytearray(b"\xf0")
            p += 1
            while p < list_end:
                c = data[p]
                p += 1
                if c >= 0xF8:
                    items.append((0, bytes((c,))))
                elif c == 0xF7:
                    sysex.append(0xF7)
                    items.append((dt, bytes(sysex)))
                    sysex = None
                    break
                elif c == 0xF4:
                    break
                elif c < 0x80:
                    sysex.append(c)
                else:
                    sysex.append(0xF7)
                    items.append((dt, bytes(sysex)))
                    sysex = None
                    p -= 1
                    break
            continue
        if b >= 0xF0:
            running_status = 0
            p += 1
            need = _COMMON_LEN.get(b, 0)
            if p + need > list_end:
                break
            msg = bytes([b] + [data[p + k] for k in range(need)])
            p += need
            items.append((dt, msg))
            if peer_state is not None:
                peer_state.see(msg)
            continue
        if b >= 0x80:
            running_status = b
            p += 1
            need = _VOICE_LEN.get(b >> 4, 0)
            if p + need > list_end:
                break
            msg = bytes([b] + [data[p + k] for k in range(need)])
            p += need
            items.append((dt, msg))
            if peer_state is not None:
                peer_state.see(msg)
            continue
        if not running_status:
            p += 1
            continue
        need = _VOICE_LEN.get(running_status >> 4, 0)
        if p + need > list_end:
            break
        msg = bytes([running_status] + [data[p + k] for k in range(need)])
        p += need
        items.append((dt, msg))
        if peer_state is not None:
            peer_state.see(msg)

    if peer_state is not None:
        peer_state.rx_running_status = running_status
        peer_state.rx_sysex = sysex
    return seq, ts, ssrc, items


class _MidiOutFramer:
    """Frame raw MIDI bytes (including split SysEx or running status) into whole messages."""

    def __init__(self):
        self._status = 0
        self._sysex = None
        self._partial = bytearray()
        self._need = 0

    def feed(self, buf, nbytes):
        n = _count(buf, nbytes)
        msgs = []
        i = 0
        while i < n:
            b = buf[i]
            i += 1
            if self._sysex is not None:
                if b < 0x80:
                    self._sysex.append(b)
                    continue
                if b >= 0xF8:
                    msgs.append(bytes((b,)))
                    continue
                sysex, self._sysex = self._sysex, None
                sysex.append(0xF7)
                msgs.append(bytes(sysex))
                if b == 0xF7:
                    continue
            if self._partial:
                if b >= 0xF8:
                    msgs.append(bytes((b,)))
                    continue
                if b >= 0x80:
                    self._partial = bytearray()
                    self._need = 0
                else:
                    self._partial.append(b)
                    if len(self._partial) == self._need:
                        msgs.append(bytes(self._partial))
                        self._partial = bytearray()
                        self._need = 0
                    continue
            if b >= 0xF8:
                msgs.append(bytes((b,)))
                continue
            if b == 0xF0:
                self._status = 0
                self._sysex = bytearray(b"\xf0")
                continue
            if b == 0xF7:
                continue
            if b >= 0xF0:
                self._status = 0
                need = _COMMON_LEN.get(b, 0)
                if not need:
                    msgs.append(bytes((b,)))
                else:
                    self._partial = bytearray((b,))
                    self._need = 1 + need
                continue
            if b >= 0x80:
                self._status = b
                need = _VOICE_LEN.get(b >> 4, 0)
                self._partial = bytearray((b,))
                self._need = 1 + need
                continue
            if self._status:
                need = _VOICE_LEN.get(self._status >> 4, 0)
                if need == 1:
                    msgs.append(bytes((self._status, b)))
                else:
                    self._partial = bytearray((self._status, b))
                    self._need = 1 + need
        return n, msgs


class _Peer:
    """One active or handshaking AppleMIDI peer."""

    def __init__(self, ssrc, name, token, ctrl_addr=None, data_addr=None):
        self.ssrc = ssrc
        self.name = name
        self.token = token
        self.ctrl_addr = ctrl_addr
        self.data_addr = data_addr
        self.active = False
        self.last_seen = _ticks_ms()
        self.feedback_seq = None
        self.last_rs_seq = None
        self.last_rs_ms = self.last_seen
        self.rx_state = _RxPeerState()


class RtpMidiIn(PortIn):
    """Input port and AppleMIDI session manager for `ports()` (host/server mode)."""

    def __init__(
        self,
        name=None,
        *,
        port=DEFAULT_PORT,
        advertise=True,
        journal=True,
        queue_limit=QUEUE_LIMIT,
        stamps=64,
        peer_timeout_ms=PEER_TIMEOUT_MS,
    ):
        PortIn.__init__(self)
        self.name = _default_name() if name is None else str(name)
        self.direction = INOUT
        self.ssrc = _rand32() or 1
        self.journal = journal
        self.queue_limit = queue_limit
        self.peer_timeout_ms = peer_timeout_ms
        self.state = "listening"
        self.links = 0
        self.dropped = 0
        self.error = None
        self.mdns_error = None
        self._advertise = advertise
        self._mdns = None
        self._last_mdns_try = _ticks_ms()
        self._pool = _socket_pool()
        self._ctrl_sock, self._data_sock, self.port, self.data_port = _bind_pair(self._pool, port)
        self._rx_buf = bytearray(2048)
        self._addr_cache = {}
        self._peers = {}  # ssrc -> _Peer
        self._msgs = []
        self._pending = b""
        self._pos = 0
        self._waiting = 0
        self._stamps = Stamps(stamps)
        self._closed = False
        self._tx_seq = 0
        self._tx_journal = _TxJournal() if journal else None
        self._framer = _MidiOutFramer()
        if advertise:
            self._try_advertise()

    @property
    def peers(self):
        """Tuple of active peer info dicts ``(ssrc, name, ip, port)``."""
        return tuple(
            (p.ssrc, p.name, p.data_addr[0], p.data_addr[1])
            for p in self._peers.values()
            if p.active and p.data_addr is not None
        )

    def _try_advertise(self):
        try:
            self._mdns = _acquire_mdns(self.name, self.port)
            self.mdns_error = None
        except (ImportError, OSError, RuntimeError) as e:
            self.mdns_error = e

    def _send(self, sock, data, addr):
        sa = self._addr_cache.get(addr)
        if sa is None:
            sa = _sockaddr(self._pool, addr[0], addr[1])
            if len(self._addr_cache) > 64:
                self._addr_cache.clear()
            self._addr_cache[addr] = sa
        try:
            sock.sendto(data, sa)
        except OSError:
            pass

    def _queue_msg(self, msg, ts):
        if len(self._msgs) >= self.queue_limit:
            self.dropped += 1
            return
        self._msgs.append(msg)
        self._waiting += len(msg)
        _stamp(self._stamps, msg[0], ts)

    def _drop_peer(self, peer, now_us):
        self._peers.pop(peer.ssrc, None)
        if peer.active:
            peer.active = False
            for msg in peer.rx_state.held.release():
                self._queue_msg(msg, now_us)
        self._update_state()

    def _update_state(self):
        if self._closed:
            self.state = "closed"
        elif any(p.active for p in self._peers.values()):
            self.state = "connected"
        else:
            self.state = "listening"

    def _handle_ctrl(self, data, addr, now_ms, now_us):
        pkt = decode_applemidi(data)
        if pkt is None:
            return
        cmd = pkt[0]
        if cmd == b"IN":
            _, version, token, ssrc, peer_name = pkt
            if version != 2:
                self._send(self._ctrl_sock, encode_invitation(b"NO", token, self.ssrc, self.name), addr)
                return
            peer = self._peers.get(ssrc)
            if peer is None:
                peer = _Peer(ssrc, peer_name, token, ctrl_addr=addr)
                self._peers[ssrc] = peer
            else:
                peer.ctrl_addr = addr
                peer.name = peer_name or peer.name
                peer.token = token
            peer.last_seen = now_ms
            self._send(self._ctrl_sock, encode_invitation(b"OK", token, self.ssrc, self.name), addr)
        elif cmd == b"BY":
            _, _, _, ssrc, _ = pkt
            peer = self._peers.get(ssrc)
            if peer is None:
                for p in list(self._peers.values()):
                    if p.ctrl_addr == addr:
                        peer = p
                        break
            if peer is not None:
                self._drop_peer(peer, now_us)
        elif cmd == b"RS":
            _, ssrc, seq = pkt
            peer = self._peers.get(ssrc)
            if peer is not None:
                peer.feedback_seq = seq
                peer.last_seen = now_ms
        elif cmd == b"CK":
            _, ssrc, count, ts1, ts2, ts3 = pkt
            peer = self._peers.get(ssrc)
            if peer is not None:
                peer.last_seen = now_ms
            if count == 0:
                self._send(self._ctrl_sock, encode_sync(self.ssrc, 1, ts1, _now_100us(), 0), addr)
            elif count == 1:
                self._send(self._ctrl_sock, encode_sync(self.ssrc, 2, ts1, ts2, _now_100us()), addr)

    def _handle_data(self, data, addr, now_ms, now_us):
        if len(data) >= 4 and data[0] == 0xFF and data[1] == 0xFF:
            pkt = decode_applemidi(data)
            if pkt is None:
                return
            cmd = pkt[0]
            if cmd == b"IN":
                _, version, token, ssrc, peer_name = pkt
                if version != 2:
                    self._send(self._data_sock, encode_invitation(b"NO", token, self.ssrc, self.name), addr)
                    return
                peer = self._peers.get(ssrc)
                if peer is None:
                    peer = _Peer(ssrc, peer_name, token, data_addr=addr)
                    self._peers[ssrc] = peer
                else:
                    peer.data_addr = addr
                    peer.name = peer_name or peer.name
                    peer.token = token
                if not peer.active:
                    peer.active = True
                    self.links += 1
                    self._update_state()
                peer.last_seen = now_ms
                self._send(self._data_sock, encode_invitation(b"OK", token, self.ssrc, self.name), addr)
            elif cmd == b"CK":
                _, ssrc, count, ts1, ts2, ts3 = pkt
                peer = self._peers.get(ssrc)
                if peer is not None:
                    peer.last_seen = now_ms
                if count == 0:
                    self._send(self._data_sock, encode_sync(self.ssrc, 1, ts1, _now_100us(), 0), addr)
                elif count == 1:
                    self._send(self._data_sock, encode_sync(self.ssrc, 2, ts1, ts2, _now_100us()), addr)
            elif cmd == b"BY":
                _, _, _, ssrc, _ = pkt
                peer = self._peers.get(ssrc)
                if peer is not None:
                    self._drop_peer(peer, now_us)
            return

        self._handle_rtp_packet(data, addr, now_ms, now_us)

    def _find_peer(self, ssrc, addr):
        peer = self._peers.get(ssrc)
        if peer is not None:
            return peer
        for p in self._peers.values():
            if p.data_addr == addr:
                return p
        return None

    def _handle_rtp_packet(self, data, addr, now_ms, now_us):
        if len(data) < 13 or (data[0] & 0xC0) != 0x80 or (data[1] & 0x7F) != 0x61:
            return
        seq, _, ssrc = struct.unpack_from(">HII", data, 2)
        peer = self._find_peer(ssrc, addr)
        if peer is None or not peer.active:
            return
        peer.last_seen = now_ms
        rx_state = peer.rx_state
        apply_journal = False
        if rx_state.rx_seq is None:
            apply_journal = True
        else:
            diff = (seq - rx_state.rx_seq) & 0xFFFF
            if diff == 0 or diff > 32768:
                return  # duplicate or out-of-order stale packet
            if diff > 1:
                apply_journal = True

        decoded = decode_rtp_midi(data, rx_state, apply_journal=apply_journal)
        if decoded is None:
            return
        rx_state.rx_seq = seq
        items = decoded[3]
        if items:
            span_us = sum(dt for dt, _ in items) * 100
            acc_us = 0
            for dt, msg in items:
                acc_us += dt * 100
                self._queue_msg(msg, _ticks_add(now_us, acc_us - span_us))

    def _drain_sock(self, sock, handler):
        buf = self._rx_buf
        while True:
            try:
                data, addr = _recv_dgram(sock, buf)
            except OSError as e:
                if _is_again(e):
                    return
                raise
            handler(data, addr, _ticks_ms(), ticks_us())

    def _check_timeouts_and_feedback(self, now_ms, now_us):
        for peer in list(self._peers.values()):
            if _ms_since(now_ms, peer.last_seen) >= self.peer_timeout_ms:
                if peer.ctrl_addr is not None:
                    self._send(self._ctrl_sock, encode_invitation(b"BY", peer.token, self.ssrc), peer.ctrl_addr)
                self._drop_peer(peer, now_us)
                continue
            if peer.active and peer.ctrl_addr is not None:
                rx_seq = peer.rx_state.rx_seq
                if rx_seq is not None and rx_seq != peer.last_rs_seq:
                    if _ms_since(now_ms, peer.last_rs_ms) >= RS_INTERVAL_MS:
                        self._send(self._ctrl_sock, encode_feedback(self.ssrc, rx_seq), peer.ctrl_addr)
                        peer.last_rs_seq = rx_seq
                        peer.last_rs_ms = now_ms

    def _service(self):
        if self._closed:
            return
        now_ms = _ticks_ms()
        if self._advertise and self._mdns is None and _ms_since(now_ms, self._last_mdns_try) >= MDNS_RETRY_MS:
            self._last_mdns_try = now_ms
            self._try_advertise()
        self._drain_sock(self._ctrl_sock, self._handle_ctrl)
        self._drain_sock(self._data_sock, self._handle_data)
        self._check_timeouts_and_feedback(_ticks_ms(), ticks_us())

    def _send_packet_to_peers(self, messages):
        active = [p for p in self._peers.values() if p.active and p.data_addr is not None]
        if not active:
            self.dropped += len(messages)
            return
        ts = _now_100us()
        batch = []
        for msg in messages:
            if msg[0] == 0xF0 and len(msg) > _MAX_MIDI_LIST:
                if batch:
                    self._send_batch(active, batch, ts)
                    batch = []
                self._send_segmented_sysex(active, msg, ts)
            else:
                batch.append(msg)
        if batch:
            self._send_batch(active, batch, ts)

    def _send_batch(self, active, messages, ts):
        self._tx_seq = (self._tx_seq + 1) & 0xFFFF
        seq = self._tx_seq
        feedback = None
        if len(active) == 1:
            feedback = active[0].feedback_seq
        journal = self._tx_journal.encode(seq, feedback) if self._tx_journal is not None else b""
        pkt = encode_rtp_midi(seq, ts, self.ssrc, messages, journal=journal)
        for peer in active:
            self._send(self._data_sock, pkt, peer.data_addr)
        if self._tx_journal is not None:
            for msg in messages:
                self._tx_journal.see(msg, seq)

    def _send_segmented_sysex(self, active, msg, ts):
        payload = msg[1:-1]
        step = _MAX_MIDI_LIST - 2
        offset = 0
        while offset < len(payload):
            chunk = payload[offset : offset + step]
            first = offset == 0
            last = offset + step >= len(payload)
            seg = bytes((0xF0 if first else 0xF7,)) + chunk + bytes((0xF7 if last else 0xF4,))
            self._send_batch(active, [seg], ts)
            offset += step

    def write(self, buf, nbytes=None):
        """Send MIDI bytes as RFC 6295 RTP-MIDI packets to all active peers."""
        if self._closed:
            raise OSError("RTP-MIDI port is closed")
        self._service()
        n, msgs = self._framer.feed(buf, nbytes)
        if msgs:
            self._send_packet_to_peers(msgs)
        return n

    def any(self):
        """How many MIDI bytes are waiting after servicing sockets."""
        if self._closed:
            return self._waiting
        if self.error is None:
            self._service()
        if not self._waiting and self.error is not None:
            raise self.error
        return self._waiting

    def readinto(self, buf, nbytes=None):
        """Read whole MIDI messages into ``buf``, returning byte count or ``None``."""
        if not self._waiting and not self.any():
            return None
        size = _count(buf, nbytes)
        n = 0
        while n < size:
            pending = self._pending
            pos = self._pos
            if pos >= len(pending):
                if not self._msgs:
                    break
                if n and len(self._msgs[0]) > size - n:
                    break
                pending = self._pending = self._msgs.pop(0)
                pos = 0
            end = min(len(pending), pos + size - n)
            while pos < end:
                buf[n] = pending[pos]
                n += 1
                pos += 1
            self._pos = pos
        self._waiting -= n
        return n or None

    def read(self, nbytes=None):
        """Read waiting MIDI bytes as ``bytes``, keeping SysEx whole when ``nbytes`` allows."""
        if not self._waiting and not self.any():
            return None
        pending = self._pending
        need = len(pending) - self._pos if self._pos < len(pending) else len(self._msgs[0])
        n = need if need > len(self._scratch) else len(self._scratch)
        return self._read(n if nbytes is None or nbytes > n else nbytes)

    def close(self):
        """Notify active peers (``BY``), release held notes, and close sockets/mDNS."""
        if self._closed:
            return
        self._closed = True
        self.state = "closed"
        now_us = ticks_us()
        for peer in list(self._peers.values()):
            if peer.ctrl_addr is not None:
                self._send(self._ctrl_sock, encode_invitation(b"BY", peer.token, self.ssrc), peer.ctrl_addr)
            self._drop_peer(peer, now_us)
        try:
            self._ctrl_sock.close()
        except OSError:
            pass
        try:
            self._data_sock.close()
        except OSError:
            pass
        _release_mdns(self._mdns)
        self._mdns = None

    deinit = close


class RtpMidiClientIn(RtpMidiIn):
    """Input port and initiator session manager for `connect_ports()`."""

    def __init__(
        self,
        name=None,
        *,
        host=None,
        port=DEFAULT_PORT,
        journal=True,
        queue_limit=QUEUE_LIMIT,
        stamps=64,
        sync_ms=SYNC_MS,
        peer_timeout_ms=PEER_TIMEOUT_MS,
        discover_interval_ms=DISCOVER_INTERVAL_MS,
        discover_timeout_ms=DISCOVER_TIMEOUT_MS,
        discover_fn=None,
    ):
        PortIn.__init__(self)
        self._target_name = name
        self._local_name = _default_name()
        self.name = self._local_name
        self.direction = INOUT
        self.ssrc = _rand32() or 1
        self.journal = journal
        self.queue_limit = queue_limit
        self.sync_ms = sync_ms
        self.peer_timeout_ms = peer_timeout_ms
        self.discover_interval_ms = discover_interval_ms
        self.discover_timeout_ms = discover_timeout_ms
        self._discover_fn = discover_fn or discover
        self._fixed_host = host
        self._fixed_port = port
        self.port = 0
        self.data_port = 0
        self.links = 0
        self.dropped = 0
        self.misses = 0
        self.error = None
        self.mdns_error = None
        self._advertise = False
        self._mdns = None
        self._pool = _socket_pool()
        self._ctrl_sock = _make_udp_socket(self._pool, 0)
        try:
            self._data_sock = _make_udp_socket(self._pool, 0)
        except BaseException:
            self._ctrl_sock.close()
            raise
        if hasattr(self._ctrl_sock, "getsockname"):
            _, self.port = _parse_addr(self._ctrl_sock.getsockname())
        if hasattr(self._data_sock, "getsockname"):
            _, self.data_port = _parse_addr(self._data_sock.getsockname())
        self._rx_buf = bytearray(2048)
        self._addr_cache = {}
        self._peers = {}
        self._msgs = []
        self._pending = b""
        self._pos = 0
        self._waiting = 0
        self._stamps = Stamps(stamps)
        self._closed = False
        self._tx_seq = 0
        self._tx_journal = _TxJournal() if journal else None
        self._framer = _MidiOutFramer()

        self._target = None  # (name, ip, port)
        self._token = 0
        self._peer = None
        self._phase = "discovering" if host is None else "inviting_ctrl"
        self.state = self._phase
        self._last_attempt_ms = _ticks_ms() - max(discover_interval_ms, INVITE_RETRY_MS)
        self._invite_started_ms = _ticks_ms()
        self._last_sync_ms = _ticks_ms()
        if host is not None:
            self._target = (name or host, host, port)
            self._start_invite(_ticks_ms())

    def _start_invite(self, now_ms):
        _, ip, port = self._target
        self._token = _rand32() or 1
        self._peer = None
        self._phase = "inviting_ctrl"
        self.state = "inviting"
        self._last_attempt_ms = now_ms
        self._invite_started_ms = now_ms
        pkt = encode_invitation(b"IN", self._token, self.ssrc, self._local_name)
        self._send(self._ctrl_sock, pkt, (ip, port))

    def _reset_session(self, now_us):
        if self._peer is not None:
            self._drop_peer(self._peer, now_us)
            self._peer = None
        self._phase = "discovering" if self._fixed_host is None else "inviting_ctrl"
        self.state = "discovering" if self._fixed_host is None else "inviting"
        if self._fixed_host is None:
            self._target = None
        self._last_attempt_ms = _ticks_ms() - INVITE_RETRY_MS

    def _try_discover(self, now_ms):
        self._last_attempt_ms = now_ms
        services = self._discover_fn(self.discover_timeout_ms)
        needle = self._target_name.lower() if self._target_name is not None else None
        for svc_name, ip, port in services:
            if svc_name == self._local_name:
                continue
            if needle is not None and needle not in svc_name.lower():
                continue
            self._target = (svc_name, ip, port)
            self._start_invite(now_ms)
            return
        self.misses += 1

    def _handle_ctrl(self, data, addr, now_ms, now_us):
        pkt = decode_applemidi(data)
        if pkt is None:
            return
        cmd = pkt[0]
        if cmd == b"OK" and self._phase == "inviting_ctrl":
            _, version, token, ssrc, peer_name = pkt
            if version != 2 or token != self._token:
                return
            _, ip, port = self._target
            self._peer = _Peer(ssrc, peer_name or self._target[0], token, ctrl_addr=(ip, port), data_addr=(ip, port + 1))
            self._peer.last_seen = now_ms
            self._peers[ssrc] = self._peer
            self._phase = "inviting_data"
            self._last_attempt_ms = now_ms
            self._send(self._data_sock, encode_invitation(b"IN", token, self.ssrc, self._local_name), (ip, port + 1))
        elif cmd == b"NO":
            _, _, token, _, _ = pkt
            if token == self._token:
                self._reset_session(now_us)
        elif cmd == b"BY":
            _, _, _, ssrc, _ = pkt
            if self._peer is not None and (self._peer.ssrc == ssrc or addr == self._peer.ctrl_addr):
                self._reset_session(now_us)
        elif cmd == b"RS":
            _, ssrc, seq = pkt
            if self._peer is not None and self._peer.ssrc == ssrc:
                self._peer.feedback_seq = seq
                self._peer.last_seen = now_ms
        elif cmd == b"CK":
            RtpMidiIn._handle_ctrl(self, data, addr, now_ms, now_us)

    def _handle_data(self, data, addr, now_ms, now_us):
        if len(data) >= 4 and data[0] == 0xFF and data[1] == 0xFF:
            pkt = decode_applemidi(data)
            if pkt is None:
                return
            cmd = pkt[0]
            if cmd == b"OK" and self._phase == "inviting_data":
                _, version, token, ssrc, _ = pkt
                if version != 2 or token != self._token or self._peer is None:
                    return
                self._peer.active = True
                self._peer.last_seen = now_ms
                self._phase = "connected"
                self.state = "connected"
                self.links += 1
                self._last_sync_ms = now_ms
                self._send(self._data_sock, encode_sync(self.ssrc, 0, _now_100us()), self._peer.data_addr)
            elif cmd == b"NO":
                _, _, token, _, _ = pkt
                if token == self._token:
                    self._reset_session(now_us)
            elif cmd == b"BY":
                _, _, _, ssrc, _ = pkt
                if self._peer is not None and self._peer.ssrc == ssrc:
                    self._reset_session(now_us)
            elif cmd == b"CK":
                RtpMidiIn._handle_data(self, data, addr, now_ms, now_us)
            return

        self._handle_rtp_packet(data, addr, now_ms, now_us)

    def _service(self):
        if self._closed:
            return
        self._drain_sock(self._ctrl_sock, self._handle_ctrl)
        self._drain_sock(self._data_sock, self._handle_data)
        now_ms = _ticks_ms()
        now_us = ticks_us()
        if self._phase == "discovering":
            if _ms_since(now_ms, self._last_attempt_ms) >= self.discover_interval_ms:
                self._try_discover(now_ms)
        elif self._phase == "inviting_ctrl":
            if self._fixed_host is None and _ms_since(now_ms, self._invite_started_ms) >= self.peer_timeout_ms:
                self._reset_session(now_us)
            elif _ms_since(now_ms, self._last_attempt_ms) >= INVITE_RETRY_MS:
                self._last_attempt_ms = now_ms
                _, ip, port = self._target
                self._send(self._ctrl_sock, encode_invitation(b"IN", self._token, self.ssrc, self._local_name), (ip, port))
        elif self._phase == "inviting_data":
            if self._fixed_host is None and _ms_since(now_ms, self._invite_started_ms) >= self.peer_timeout_ms:
                self._reset_session(now_us)
            elif _ms_since(now_ms, self._last_attempt_ms) >= INVITE_RETRY_MS:
                self._last_attempt_ms = now_ms
                _, ip, port = self._target
                self._send(self._data_sock, encode_invitation(b"IN", self._token, self.ssrc, self._local_name), (ip, port + 1))
        elif self._phase == "connected" and self._peer is not None:
            if _ms_since(now_ms, self._peer.last_seen) >= self.peer_timeout_ms:
                if self._peer.ctrl_addr is not None:
                    self._send(self._ctrl_sock, encode_invitation(b"BY", self._peer.token, self.ssrc), self._peer.ctrl_addr)
                self._reset_session(now_us)
                return
            if _ms_since(now_ms, self._last_sync_ms) >= self.sync_ms:
                self._last_sync_ms = now_ms
                self._send(self._data_sock, encode_sync(self.ssrc, 0, _now_100us()), self._peer.data_addr)
            rx_seq = self._peer.rx_state.rx_seq
            if rx_seq is not None and rx_seq != self._peer.last_rs_seq:
                if _ms_since(now_ms, self._peer.last_rs_ms) >= RS_INTERVAL_MS:
                    self._send(self._ctrl_sock, encode_feedback(self.ssrc, rx_seq), self._peer.ctrl_addr)
                    self._peer.last_rs_seq = rx_seq
                    self._peer.last_rs_ms = now_ms


class RtpMidiOut(PortOut):
    """The output port returned alongside `RtpMidiIn`."""

    def __init__(self, link):
        self.link = link

    def write(self, buf, nbytes=None):
        return self.link.write(buf, nbytes)

    def close(self):
        self.link.close()

    deinit = close


def ports(
    name=None,
    *,
    port=DEFAULT_PORT,
    advertise=True,
    journal=True,
    queue_limit=QUEUE_LIMIT,
    stamps=64,
    peer_timeout_ms=PEER_TIMEOUT_MS,
):
    """``(midi_in, midi_out)``: listen for AppleMIDI peers on ``port`` / ``port + 1``.

    Args:
        name: mDNS / AppleMIDI session name; ``boarddev.name()`` when ``None``.
        port: UDP control port (data port is ``port + 1``); default 5004.
        advertise: advertise ``_apple-midi._udp`` over mDNS when ``True``.
        journal: include RFC 6295 Recovery Journal (Chapter C + N) on writes.
        queue_limit: maximum queued incoming MIDI messages before dropping oldest.
        stamps: arrival-timestamp ring size.
        peer_timeout_ms: drop quiet peers after this many milliseconds.
    """
    link = RtpMidiIn(
        name,
        port=port,
        advertise=advertise,
        journal=journal,
        queue_limit=queue_limit,
        stamps=stamps,
        peer_timeout_ms=peer_timeout_ms,
    )
    return link, RtpMidiOut(link)


host_ports = ports


def connect_ports(
    name=None,
    *,
    host=None,
    port=DEFAULT_PORT,
    journal=True,
    queue_limit=QUEUE_LIMIT,
    stamps=64,
    sync_ms=SYNC_MS,
    peer_timeout_ms=PEER_TIMEOUT_MS,
    discover_interval_ms=DISCOVER_INTERVAL_MS,
    discover_timeout_ms=DISCOVER_TIMEOUT_MS,
    discover_fn=None,
):
    """``(midi_in, midi_out)``: initiate an AppleMIDI session to a host.

    If ``host`` is given, invites ``(host, port)`` directly. Otherwise
    periodically discovers ``_apple-midi._udp`` services via mDNS, matching
    substring ``name`` (case-insensitive) while ignoring our own
    ``boarddev.name()``. Auto-reconnects on disconnect or timeout.
    """
    link = RtpMidiClientIn(
        name,
        host=host,
        port=port,
        journal=journal,
        queue_limit=queue_limit,
        stamps=stamps,
        sync_ms=sync_ms,
        peer_timeout_ms=peer_timeout_ms,
        discover_interval_ms=discover_interval_ms,
        discover_timeout_ms=discover_timeout_ms,
        discover_fn=discover_fn,
    )
    return link, RtpMidiOut(link)
