# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""usbdev.device.mtp serves a folder to a computer as a portable device.

These tests run the module's own file against a fake controller and play the
computer's side of each MTP transaction over a temporary folder: the command
container, the data phase in either direction, and the response. They cover
browsing, copying both ways, a folder, a delete, a rename, the hidden name a
file has while it arrives, and the events a board-side change sends.
"""

import importlib.util
import os
import pathlib
import shutil
import struct
import sys
import tempfile
import types
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SOURCE = ROOT / "packages" / "usb" / "usbdev-device-mtp" / "usbdev" / "device" / "mtp.py"

EP_OUT, EP_IN, EP_EVENT = 0x01, 0x81, 0x82
_FAKED = ("micropython", "usb", "usb.device", "usb.device.core", "usbdev.device.mtp")

OK = 0x2001
ROOT_PARENT = 0xFFFFFFFF


class Interface:
    """usb.device.core.Interface as the device uses it: transfers queue up
    for the test to complete."""

    def __init__(self):
        self.queue = []

    def on_open(self):
        pass

    def on_reset(self):
        pass

    def is_open(self):
        return True

    def xfer_pending(self, ep):
        return any(e == ep for e, _, _ in self.queue)

    def submit_xfer(self, ep, buf, cb):
        self.queue.append((ep, buf, cb))


def _load():
    micropython = types.ModuleType("micropython")
    micropython.const = lambda v: v
    core = types.ModuleType("usb.device.core")
    core.Interface = Interface
    core.split_bmRequestType = lambda b: (b >> 7, (b >> 5) & 3, b & 31)
    pkg = types.ModuleType("usb.device")
    pkg.__path__ = []
    usb = types.ModuleType("usb")
    usb.__path__ = []
    usb.device = pkg
    saved = {k: sys.modules.get(k) for k in _FAKED}
    sys.modules.update({"micropython": micropython, "usb": usb, "usb.device": pkg, "usb.device.core": core})
    spec = importlib.util.spec_from_file_location("usbdev.device.mtp", SOURCE)
    module = importlib.util.module_from_spec(spec)
    sys.modules["usbdev.device.mtp"] = module
    spec.loader.exec_module(module)
    return module, saved


def _ptp_str(text):
    if not text:
        return b"\x00"
    return bytes([len(text) + 1]) + (text + "\0").encode("utf-16-le")


def _read_str(buf, offset):
    n = buf[offset]
    raw = bytes(buf[offset + 1 : offset + 1 + 2 * n])
    return raw.decode("utf-16-le").rstrip("\0"), offset + 1 + 2 * n


def _object_info(name, size, fmt=0x3000):
    head = struct.pack("<IHHIHIIIIIII", 0, fmt, 0, size, 0, 0, 0, 0, 0, 0, 0, 0)
    head += struct.pack("<HII", 0, 0, 0)
    return head + _ptp_str(name) + b"\x00\x00\x00"


def _array32(data):
    (n,) = struct.unpack_from("<I", data, 0)
    return list(struct.unpack_from("<%dI" % n, data, 4))


class Computer:
    """The computer's side: sends containers into the device's OUT transfers
    and reads what it puts on its IN endpoints."""

    def __init__(self, dev, bulk_len=64):
        self.dev = dev
        self.bulk_len = bulk_len
        self.tid = 0
        self.events = []

    def step_in(self):
        """Complete the first queued IN transfer; return (endpoint, bytes), or None."""
        for i, (ep, buf, cb) in enumerate(self.dev.queue):
            if ep in (EP_IN, EP_EVENT):
                del self.dev.queue[i]
                data = bytes(buf)
                if ep == EP_EVENT:
                    n = (len(data) - 12) // 4
                    self.events.append((struct.unpack_from("<H", data, 6)[0],) + struct.unpack_from("<%dI" % n, data, 12))
                cb(ep, 0, len(data))
                return ep, data
        return None

    def out(self, data, zlp=False):
        """Send *data* into the device's OUT transfers, then an empty packet if *zlp*."""
        pos = 0
        while True:
            for i, (ep, buf, cb) in enumerate(self.dev.queue):
                if ep == EP_OUT:
                    break
            else:
                raise AssertionError("device isn't reading")
            del self.dev.queue[i]
            if pos >= len(data):
                cb(ep, 0, 0)
                return
            n = min(len(buf), len(data) - pos)
            buf[:n] = data[pos : pos + n]
            pos += n
            cb(ep, 0, n)
            if pos >= len(data) and not zlp:
                return

    def run(self, code, *params, data=None):
        """One transaction; returns (response code, response params, data in)."""
        self.tid += 1
        cmd = struct.pack("<IHHI", 12 + 4 * len(params), 1, code, self.tid)
        cmd += b"".join(struct.pack("<I", p) for p in params)
        self.out(cmd)
        if data is not None:
            container = struct.pack("<IHHI", 12 + len(data), 2, code, self.tid) + data
            self.out(container, zlp=len(container) % self.bulk_len == 0)
        stream = b""
        got = b""
        while True:
            step = self.step_in()
            if step is None:
                raise AssertionError("device went quiet without answering 0x%04x" % code)
            ep, chunk = step
            if ep != EP_IN:
                continue
            stream += chunk
            while len(stream) >= 12:
                length, kind, rcode, tid = struct.unpack_from("<IHHI", stream, 0)
                if len(stream) < length:
                    break
                body, stream = stream[12:length], stream[length:]
                if kind == 2:
                    got = body
                elif kind == 3:
                    assert tid == self.tid
                    # What the device queues next must be its read of a command.
                    assert any(e == EP_OUT for e, _, _ in self.dev.queue)
                    return rcode, struct.unpack("<%dI" % (len(body) // 4), body), got

    def drain_events(self):
        while self.step_in():
            pass
        out, self.events = self.events, []
        return out


class MTPTests(unittest.TestCase):
    def setUp(self):
        self.mtp, self._saved = _load()
        self.tmp = tempfile.mkdtemp()
        self.flash = os.path.join(self.tmp, "flash")
        self.sd = os.path.join(self.flash, "sd")
        os.makedirs(os.path.join(self.flash, "data"))
        with open(os.path.join(self.flash, "main.py"), "w") as f:
            f.write("print('hello')\n")
        with open(os.path.join(self.flash, "data", "notes.txt"), "wb") as f:
            f.write(b"x" * 5000)
        self.dev = self.mtp.MTPInterface(((self.flash, "Flash"), (self.sd, "SD card")), name="Test board")
        self.dev.ep_out, self.dev.ep_in, self.dev.ep_event = EP_OUT, EP_IN, EP_EVENT
        self.dev.on_open()
        self.pc = Computer(self.dev)

    def tearDown(self):
        shutil.rmtree(self.tmp)
        for k, v in self._saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v

    def _open(self):
        self.assertEqual(self.pc.run(0x1002, 1)[0], OK)

    def _names(self, parent=ROOT_PARENT, sid=0x00010001):
        code, _, data = self.pc.run(0x1007, sid, 0, parent)
        self.assertEqual(code, OK)
        out = {}
        for h in _array32(data):
            code, _, info = self.pc.run(0x1008, h)
            self.assertEqual(code, OK)
            name, _ = _read_str(info, 52)
            out[name] = (h, struct.unpack_from("<H", info, 4)[0], struct.unpack_from("<I", info, 8)[0])
        return out

    def _send(self, name, payload, parent=ROOT_PARENT, sid=0x00010001):
        code, params, _ = self.pc.run(0x100C, sid, parent, data=_object_info(name, len(payload)))
        self.assertEqual(code, OK)
        self.assertEqual(self.pc.run(0x100D, data=payload)[0], OK)
        return params[2]

    def _answer(self):
        while True:
            ep, chunk = self.pc.step_in()
            if ep == EP_IN and len(chunk) >= 12 and struct.unpack_from("<H", chunk, 4)[0] == 3:
                return struct.unpack_from("<H", chunk, 6)[0]

    def test_device_info_names_the_board(self):
        code, _, data = self.pc.run(0x1001)
        self.assertEqual(code, OK)
        self.assertEqual(struct.unpack_from("<H", data, 0)[0], 100)
        _, pos = _read_str(data, 8)  # vendor extension
        pos += 2
        for _ in range(5):  # operations, events, device and capture properties, playback formats
            (n,) = struct.unpack_from("<I", data, pos)
            pos += 4 + 2 * n
        maker, pos = _read_str(data, pos)
        model, pos = _read_str(data, pos)
        self.assertEqual((maker, model), ("PyDevices", "Test board"))

    def test_session_comes_first(self):
        self.assertEqual(self.pc.run(0x1004)[0], 0x2003)
        self._open()
        self.assertEqual(self.pc.run(0x1002, 1)[0], 0x201E)

    def test_storages_follow_their_folders(self):
        self._open()
        self.assertEqual(_array32(self.pc.run(0x1004)[2]), [0x00010001])
        os.mkdir(self.sd)
        self.assertEqual(self.dev.refresh(), 1)
        self.assertEqual(self.pc.drain_events(), [(0x4004, 0x00020001)])
        self.assertEqual(_array32(self.pc.run(0x1004)[2]), [0x00010001, 0x00020001])
        self.assertEqual(self.pc.run(0x1005, 0x00020001)[0], OK)
        # The card's folder is a storage of its own, not a folder in the flash.
        self.assertNotIn("sd", self._names())
        os.rmdir(self.sd)
        self.assertEqual(self.dev.refresh(), 1)
        self.assertEqual(self.pc.drain_events(), [(0x4005, 0x00020001)])
        self.assertEqual(self.pc.run(0x1005, 0x00020001)[0], 0x2008)

    def test_browse_and_copy_from_the_board(self):
        self._open()
        root = self._names()
        self.assertEqual(sorted(root), ["data", "main.py"])
        self.assertEqual(root["data"][1], 0x3001)
        self.assertEqual(root["main.py"][1:], (0x3004, 15))
        inner = self._names(root["data"][0])
        self.assertEqual(inner["notes.txt"][2], 5000)
        code, _, data = self.pc.run(0x1009, inner["notes.txt"][0])
        self.assertEqual((code, data), (OK, b"x" * 5000))
        code, params, data = self.pc.run(0x101B, inner["notes.txt"][0], 4990, 100)
        self.assertEqual((code, params, data), (OK, (10,), b"x" * 10))

    def test_a_data_phase_on_a_packet_boundary_ends_with_an_empty_packet(self):
        self._open()
        with open(os.path.join(self.flash, "even.bin"), "wb") as f:
            f.write(bytes(64 * 3 - 12))
        h = self._names()["even.bin"][0]
        self.pc.tid += 1
        self.pc.out(struct.pack("<IHHII", 16, 1, 0x1009, self.pc.tid, h))
        sizes = []
        while True:
            _, chunk = self.pc.step_in()
            sizes.append(len(chunk))
            if len(chunk) == 12 and struct.unpack_from("<H", chunk, 4)[0] == 3:
                break
        self.assertEqual(sizes, [192, 0, 12])

    def test_copy_to_the_board_and_read_it_there(self):
        self._open()
        payload = bytes(range(256)) * 40
        h = self._send("song.wav", payload)
        with open(os.path.join(self.flash, "song.wav"), "rb") as f:
            self.assertEqual(f.read(), payload)
        self.assertEqual(self._names()["song.wav"], (h, 0x3008, len(payload)))
        self.assertEqual(self.dev.files_received, 1)
        # A copy that ends on a packet boundary is followed by an empty packet.
        self._send("even.bin", bytes(64 * 2 - 12))
        self.assertEqual(os.path.getsize(os.path.join(self.flash, "even.bin")), 116)
        self.assertEqual(self.pc.run(0x1004)[0], OK)

    def test_a_file_arrives_under_a_hidden_name(self):
        self._open()
        payload = bytes(range(200))
        code, params, _ = self.pc.run(0x100C, 0x00010001, ROOT_PARENT, data=_object_info("main.py", 200))
        self.assertEqual(code, OK)
        self.assertEqual(params[2], self._names()["main.py"][0])
        self.pc.tid += 1
        self.pc.out(struct.pack("<IHHI", 12, 1, 0x100D, self.pc.tid))
        container = struct.pack("<IHHI", 212, 2, 0x100D, self.pc.tid) + payload
        self.pc.out(container[:64])
        # Part of the file is in: the board still reads the old one whole,
        # and a listing doesn't show the hidden one.
        with open(os.path.join(self.flash, "main.py")) as f:
            self.assertEqual(f.read(), "print('hello')\n")
        self.assertIn(".mtp-part-main.py", os.listdir(self.flash))
        self.pc.out(container[64:])
        self.assertEqual(self._answer(), OK)
        with open(os.path.join(self.flash, "main.py"), "rb") as f:
            self.assertEqual(f.read(), payload)
        self.assertNotIn(".mtp-part-main.py", os.listdir(self.flash))
        self.assertEqual(sorted(self._names()), ["data", "main.py"])

    def test_make_a_folder_and_delete(self):
        self._open()
        code, params, _ = self.pc.run(0x100C, 0x00010001, ROOT_PARENT, data=_object_info("music", 0, 0x3001))
        self.assertEqual(code, OK)
        folder = params[2]
        self.assertTrue(os.path.isdir(os.path.join(self.flash, "music")))
        h = self._send("a.mp3", b"abc", parent=folder)
        self.assertEqual(os.listdir(os.path.join(self.flash, "music")), ["a.mp3"])
        self.assertEqual(self.pc.run(0x100B, h)[0], OK)
        self.assertEqual(os.listdir(os.path.join(self.flash, "music")), [])
        self._send("b.mp3", b"abc", parent=folder)
        self.assertEqual(self.pc.run(0x100B, folder)[0], OK)
        self.assertFalse(os.path.exists(os.path.join(self.flash, "music")))
        self.assertEqual(self.pc.run(0x1008, folder)[0], 0x2009)

    def test_rename(self):
        self._open()
        h = self._names()["main.py"][0]
        self.assertEqual(self.pc.run(0x9804, h, 0xDC07, data=_ptp_str("boot.py"))[0], OK)
        self.assertTrue(os.path.exists(os.path.join(self.flash, "boot.py")))
        self.assertEqual(self._names()["boot.py"][0], h)

    def test_prop_list_answers_a_folder(self):
        self._open()
        code, _, data = self.pc.run(0x9805, ROOT_PARENT, 0, ROOT_PARENT, 0, 1)
        self.assertEqual(code, OK)
        (count,) = struct.unpack_from("<I", data, 0)
        self.assertEqual(count, 2 * 9)
        names = set()
        pos = 4
        for _ in range(count):
            _, prop, kind = struct.unpack_from("<IHH", data, pos)
            pos += 8
            if kind == 0xFFFF:
                value, pos = _read_str(data, pos)
                if prop == 0xDC07:
                    names.add(value)
            else:
                pos += {4: 2, 6: 4, 8: 8, 10: 16}[kind]
        self.assertEqual(pos, len(data))
        self.assertEqual(names, {"data", "main.py"})

    def test_board_changes_reach_the_computer(self):
        self._open()
        root = self._names()
        notes = self._names(root["data"][0])["notes.txt"][0]
        self.pc.drain_events()
        with open(os.path.join(self.flash, "log.txt"), "w") as f:
            f.write("one")
        with open(os.path.join(self.flash, "data", "notes.txt"), "ab") as f:
            f.write(b"more")
        os.remove(os.path.join(self.flash, "main.py"))
        self.assertEqual(self.dev.refresh(), 3)
        events = self.pc.drain_events()
        self.assertEqual(sorted(e[0] for e in events), [0x4002, 0x4003, 0x4007])
        self.assertIn((0x4003, root["main.py"][0]), events)
        self.assertIn((0x4007, notes), events)
        self.assertEqual(self.pc.run(0x1008, root["main.py"][0])[0], 0x2009)
        self.assertEqual(self.dev.refresh(), 0)

    def _refresh_in_steps(self):
        """Refresh with no time to spare: one entry per call. Returns (sent, calls)."""
        sent = calls = 0
        while True:
            sent += self.dev.refresh(budget_ms=0)
            calls += 1
            if self.dev._sweep is None:
                return sent, calls
            self.assertLess(calls, 100)

    def test_refresh_with_a_budget_carries_on(self):
        self._open()
        root = self._names()
        self._names(root["data"][0])
        self.pc.drain_events()
        with open(os.path.join(self.flash, "log.txt"), "w") as f:
            f.write("one")
        with open(os.path.join(self.flash, "data", "notes.txt"), "ab") as f:
            f.write(b"more")
        sent, calls = self._refresh_in_steps()
        self.assertEqual(sent, 2)
        self.assertGreater(calls, 3)
        self.assertEqual(sorted(e[0] for e in self.pc.drain_events()), [0x4002, 0x4007])
        self.assertEqual(self._refresh_in_steps()[0], 0)

    def test_refresh_looks_at_the_newest_listing_first(self):
        self._open()
        root = self._names()
        data = root["data"][0]
        self._names(data)
        self.pc.drain_events()
        with open(os.path.join(self.flash, "log.txt"), "w") as f:
            f.write("one")
        with open(os.path.join(self.flash, "data", "more.txt"), "w") as f:
            f.write("two")
        self.assertEqual(self.dev.refresh(), 2)
        added = [e[1] for e in self.pc.drain_events()]
        self.assertEqual([self.dev._objects[h][1] for h in added], [data, 0])

    def test_refresh_drops_a_listing_the_computer_raced(self):
        self._open()
        self._names()
        self.pc.drain_events()
        self.assertEqual(self.dev.refresh(budget_ms=0), 0)  # root's listing started
        self.assertIsNotNone(self.dev._scan)
        sent = self._send("copied.txt", b"abc")
        self.pc.drain_events()
        self.assertEqual(self._refresh_in_steps()[0], 0)
        self.assertEqual(self._refresh_in_steps()[0], 0)
        self.assertEqual(self.pc.drain_events(), [])
        self.assertEqual(self.pc.run(0x1008, sent)[0], OK)

    def test_read_only_refuses_writes_and_keeps_in_step(self):
        self.dev.readonly = True
        self._open()
        code, _, _ = self.pc.run(0x100C, 0x00010001, ROOT_PARENT, data=_object_info("x.txt", 3))
        self.assertEqual(code, 0x200E)
        self.assertEqual(self.pc.run(0x100B, self._names()["main.py"][0])[0], 0x200E)
        self.assertEqual(self.pc.run(0x1004)[0], OK)

    def test_unknown_operation_with_data_keeps_in_step(self):
        self._open()
        self.assertEqual(self.pc.run(0x9811, 1, data=b"\0" * 8)[0], 0x2005)
        self.assertEqual(self.pc.run(0x1004)[0], OK)

    def test_full_store_answers_store_full(self):
        self._open()
        real_open = open

        class Full:
            def __init__(self, path, mode):
                self.f = real_open(path, mode)

            def write(self, piece):
                raise OSError(28, "No space left on device")

            def close(self):
                self.f.close()

        self.mtp.open = Full
        try:
            code, _, _ = self.pc.run(0x100C, 0x00010001, ROOT_PARENT, data=_object_info("big.bin", 10))
            self.assertEqual(code, OK)
            code, _, _ = self.pc.run(0x100D, data=b"0123456789")
        finally:
            del self.mtp.open
        self.assertEqual(code, 0x200C)
        self.assertEqual(sorted(os.listdir(self.flash)), ["data", "main.py"])

    def test_status_and_reset_requests(self):
        status = self.dev.on_interface_control_xfer(1, struct.pack("BBHHH", 0xA1, 0x67, 0, 0, 4))
        self.assertEqual(bytes(status), b"\x04\x00\x01\x20")
        self._open()
        self.assertTrue(self.dev.on_interface_control_xfer(3, struct.pack("BBHHH", 0x21, 0x66, 0, 0, 0)))
        self.assertEqual(self.pc.run(0x1004)[0], 0x2003)


if __name__ == "__main__":
    unittest.main()
