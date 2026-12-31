# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Tests for ``displaydev.httpdisplay``: a browser's view of the frame.

A client here speaks to the server as the page does: it fetches the page,
opens the WebSocket, rebuilds the frame from the rectangles it is sent, and
sends a click back. It runs against the server in CPython (plain-Python
comparisons, raw rectangles) and under unix MicroPython (viper, with runs).
"""

import base64
import binascii
import json
import os
import socket
import struct
import subprocess
import sys
import time
import types
import unittest
from unittest import mock

import _env
import _mprun
import httpserver
import multimer
import inputevents

try:
    import PIL

    _has_pil = True
except ImportError:
    _has_pil = False


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _connect(port, timeout=10):
    end = time.time() + timeout
    while True:
        try:
            return socket.create_connection(("127.0.0.1", port), timeout=5)
        except OSError:
            if time.time() > end:
                raise
            time.sleep(0.05)


class _Client:
    """The page's side of the WebSocket."""

    def __init__(self, port, pump=None):
        self._pump = pump
        self.sock = _connect(port)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall(
            (
                "GET /display/ws HTTP/1.1\r\nHost: x\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                "Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n" % key
            ).encode()
        )
        self.buf = b""
        head = self._until(b"\r\n\r\n")
        assert head.startswith(b"HTTP/1.1 101"), head
        self.frame = None
        self.w = self.h = 0
        self.encodings = set()

    def _fill(self):
        if self._pump is None:
            data = self.sock.recv(65536)
        else:
            limit = self.sock.gettimeout()
            end = None if limit is None else time.monotonic() + limit
            self.sock.settimeout(0.01)
            try:
                while True:
                    try:
                        data = self.sock.recv(65536)
                        break
                    except socket.timeout:
                        if end is not None and time.monotonic() >= end:
                            raise
                        self._pump()
            finally:
                self.sock.settimeout(limit)
        if not data:
            raise ConnectionError("closed")
        self.buf += data

    def _until(self, mark):
        while mark not in self.buf:
            self._fill()
        i = self.buf.index(mark) + len(mark)
        out, self.buf = self.buf[:i], self.buf[i:]
        return out

    def _take(self, n):
        while len(self.buf) < n:
            self._fill()
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def message(self):
        """``(opcode, payload)`` of the next message from the server."""
        b0, b1 = self._take(2)
        n = b1 & 0x7F
        if n == 126:
            n = struct.unpack(">H", self._take(2))[0]
        elif n == 127:
            n = struct.unpack(">Q", self._take(8))[0]
        return b0 & 0x0F, self._take(n)

    def send(self, obj):
        payload = json.dumps(obj).encode()
        mask = os.urandom(4)
        masked = bytes(c ^ mask[i & 3] for i, c in enumerate(payload))
        self.sock.sendall(bytes((0x81, 0x80 | len(payload))) + mask + masked)

    def apply(self, payload):
        """Paint one update into ``frame``, as the page's paint() does."""
        o = 0
        while o + 16 <= len(payload):
            x, y, w, h, enc, _, n = struct.unpack_from("<6HI", payload, o)
            data = payload[o + 16 : o + 16 + n]
            o += 16 + n + (n & 1)
            self.encodings.add(enc)
            pixels = []
            if enc == 0:
                pixels = [data[i : i + 2] for i in range(0, n, 2)]
            elif enc == 2:
                from io import BytesIO

                from PIL import Image

                img = Image.open(BytesIO(data)).convert("RGB")
                assert img.size == (w, h), (img.size, w, h)
                for py in range(h):
                    for px in range(w):
                        r, g, b = img.getpixel((px, py))
                        v = ((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3)
                        pixels.append(struct.pack("<H", v))
            elif enc == 3:
                k = struct.unpack_from("<H", data, 0)[0]
                pal = [data[4 + 2 * i : 6 + 2 * i] for i in range(k)]
                q = 4 + 2 * k
                for i in range(w * h):
                    v = data[q + (i >> 1)]
                    pixels.append(pal[v & 15 if i & 1 else v >> 4])
            else:
                for i in range(0, n, 4):
                    count = struct.unpack_from("<H", data, i)[0]
                    pixels.extend([data[i + 2 : i + 4]] * count)
            assert len(pixels) == w * h, (len(pixels), w, h)
            for r in range(h):
                for c in range(w):
                    p = ((y + r) * self.w + x + c) * 2
                    self.frame[p : p + 2] = pixels[r * w + c]

    def until_crc(self, crc, timeout=10):
        """Apply updates until the rebuilt frame's CRC is ``crc``."""
        self.sock.settimeout(timeout)
        while binascii.crc32(bytes(self.frame)) != crc:
            op, payload = self.message()
            if op == 2:
                self.apply(payload)

    def hello(self):
        op, payload = self.message()
        assert op == 1, op
        msg = json.loads(payload)
        self.w, self.h = msg["w"], msg["h"]
        self.frame = bytearray(self.w * self.h * 2)
        return msg

    def close(self):
        self.sock.close()


def _get_page(port, path="/display/", pump=None):
    s = _connect(port)
    s.sendall(b"GET %s HTTP/1.1\r\nHost: x\r\n\r\n" % path.encode())
    data = b""
    end = time.monotonic() + 10
    if pump is not None:
        s.settimeout(0.01)
    while True:
        try:
            chunk = s.recv(65536)
        except socket.timeout:
            if pump is None or time.monotonic() >= end:
                raise
            pump()
            continue
        if not chunk:
            break
        data += chunk
    s.close()
    return data


class TestOnCPython(unittest.TestCase):
    def setUp(self):
        from displaydev.httpdisplay import HttpDisplay

        self.port = _free_port()
        self.d = HttpDisplay(70, 40, port=self.port, quiet=True)
        self.addCleanup(httpserver.server().close)
        self.d.fill(0)
        self.d.fill_rect(3, 4, 20, 10, 0xF800)
        for i in range(70):
            self.d.pixel(i, 37, i * 409 & 0xFFFF)

    def tearDown(self):
        self.d.deinit()

    def _crc(self):
        return binascii.crc32(bytes(self.d._raw_buffer))

    def test_a_board_says_its_host_name_too(self):
        from displaydev import httpdisplay

        board = types.ModuleType("network")
        board.hostname = lambda: "omnipython-d0a23a"
        with mock.patch.dict(sys.modules, {"network": board}):
            self.assertEqual(httpdisplay._own_name(), "omnipython-d0a23a")
        self.assertIsNone(self.d.server.name_url, "a desktop has no host name of its own")

    def test_page(self):
        data = _get_page(self.port, pump=multimer.pump)
        self.assertTrue(data.startswith(b"HTTP/1.1 200"))
        self.assertIn(b'<canvas id="c"', data)
        self.assertIn(b"Content-Length: %d\r\n" % len(data.split(b"\r\n\r\n", 1)[1]), data)

    def test_the_display_describes_itself_for_the_network_folder(self):
        entry = self.d.server.entry
        self.assertIsNotNone(entry, "the display is advertised by default")
        self.assertEqual(entry.kind, "board", "the board's one entry")
        data = _get_page(self.port, "/description.xml", pump=multimer.pump)
        self.assertTrue(data.startswith(b"HTTP/1.1 200"), data[:40])
        self.assertIn(b"<presentationURL>http://x:%d/</presentationURL>" % self.port, data)
        # The board's page opens its only service, the display.
        self.assertIn(b"Location: /display/", _get_page(self.port, "/", pump=multimer.pump))
        self.d.server.close()
        self.assertTrue(entry.advertised)
        self.assertIn(b"Nothing is served yet", _get_page(self.port, "/", pump=multimer.pump))
        httpserver.server().close()
        self.assertFalse(entry.advertised)

    def test_not_advertised_when_asked(self):
        from displaydev.httpdisplay import HttpDisplay

        # A second display shares the board's one server, under its own path.
        d = HttpDisplay(8, 8, quiet=True, advertise=False, path="/second")
        try:
            self.assertEqual(d.server.port, self.port)
            self.assertIn(b"<canvas", _get_page(self.port, "/second/", pump=multimer.pump))
            self.assertIsNone(d.server.entry)
            d.server.poll()
        finally:
            d.deinit()

    def test_the_page_is_titled_with_the_board_name(self):
        from displaydev import httpdisplay

        page = httpdisplay._titled(httpdisplay.PAGE, "kitchen-<panel>")
        self.assertIn(b"<title>kitchen-&lt;panel&gt;</title>", page)
        self.assertNotIn(b"<title>Display</title>", page)
        self.assertEqual(httpdisplay._titled(httpdisplay.PAGE, None), httpdisplay.PAGE)
        board = types.ModuleType("boarddev")
        board.name = lambda: "omnipython-d0a23a"
        with mock.patch.dict(sys.modules, {"boarddev": board}):
            self.assertEqual(httpdisplay._board_name(), "omnipython-d0a23a")
        name = httpdisplay._board_name()
        want = b"<title>%s</title>" % (name.encode() if name else b"Display")
        self.assertIn(want, _get_page(self.port, pump=multimer.pump), "the served page carries the board's name")

    def test_frame_click_and_takeover(self):
        a = _Client(self.port, pump=multimer.pump)
        self.assertEqual(a.hello(), {"w": 70, "h": 40, "swap": 0})
        a.until_crc(self._crc())

        # A click comes back as a button event at the frame's coordinates.
        a.send(["d", 12, 20, 1, 0, 1])
        deadline = time.time() + 5
        got = []
        while not got and time.time() < deadline:
            got = [e for e in self.d.get_events() if e.type == inputevents.MOUSEBUTTONDOWN]
            multimer.sleep_ms(10)
        self.assertEqual(got[0].pos, (12, 20))
        self.assertEqual(got[0].button, 1)

        # Drawing after the first update reaches the browser too.
        self.d.fill_rect(40, 2, 5, 5, 0x001F)
        a.until_crc(self._crc())

        # A second browser takes over; the first is told so.
        b = _Client(self.port, pump=multimer.pump)
        b.hello()
        b.until_crc(self._crc())
        a.sock.settimeout(5)
        op, payload = a.message()
        self.assertEqual((op, json.loads(payload)), (1, {"bye": "taken"}))
        a.close()
        b.close()


class TestPassword(unittest.TestCase):
    def setUp(self):
        from displaydev.httpdisplay import HttpDisplay

        self.port = _free_port()
        self.d = HttpDisplay(64, 32, port=self.port, password="sesame", quiet=True)
        self.addCleanup(httpserver.server().close)
        self.d.fill_rect(2, 2, 10, 10, 0xF800)

    def tearDown(self):
        self.d.deinit()

    def _text(self, c):
        c.sock.settimeout(5)
        op, payload = c.message()
        self.assertEqual(op, 1)
        return json.loads(payload)

    def test_wrong_then_right(self):
        a = _Client(self.port, pump=multimer.pump)
        self.assertEqual(self._text(a), {"auth": 1})
        a.send(["p", "nope"])
        self.assertEqual(self._text(a), {"bye": "password"})
        a.close()

        b = _Client(self.port, pump=multimer.pump)
        self.assertEqual(self._text(b), {"auth": 1})
        b.send(["p", "sesame"])
        self.assertEqual(b.hello(), {"w": 64, "h": 32, "swap": 0})
        b.until_crc(binascii.crc32(bytes(self.d._raw_buffer)))

        # A stranger without the password doesn't take it away.
        c = _Client(self.port, pump=multimer.pump)
        self.assertEqual(self._text(c), {"auth": 1})
        c.send(["p", "guess"])
        self.assertEqual(self._text(c), {"bye": "password"})
        self.assertTrue(self.d.server.connected)
        self.d.fill_rect(30, 10, 5, 5, 0x07E0)
        b.until_crc(binascii.crc32(bytes(self.d._raw_buffer)))
        b.close()
        c.close()

    def test_video_player_needs_it(self):
        s = _connect(self.port)
        s.sendall(b"GET /display/stream.mjpg HTTP/1.1\r\nHost: x\r\n\r\n")
        s.settimeout(0.01)
        end = time.monotonic() + 5
        while True:
            try:
                data = s.recv(100)
                break
            except socket.timeout:
                if time.monotonic() >= end:
                    raise
                multimer.pump()
        self.assertTrue(data.startswith(b"HTTP/1.1 401"))
        s.close()


def _line(proc, prefix):
    """The server's next output line that starts with ``prefix``."""
    while True:
        line = proc.stdout.readline()
        if not line:
            raise AssertionError("the server ended before printing %r" % prefix)
        if line.startswith(prefix):
            return line.strip()


class TestMirror(unittest.TestCase):
    def test_mirror_serves_an_existing_framebuffer(self):
        from displaydev.fbdisplay import FBDisplay
        from displaydev.httpdisplay import DisplayServer, mirror

        display = FBDisplay(bytearray(8 * 8 * 2), 8, 8, quiet=True)
        self.addCleanup(display.deinit)
        port = _free_port()
        server = mirror(display, port=port, advertise=False)
        self.addCleanup(server.close)
        self.assertIsInstance(server, DisplayServer)
        self.assertIs(server.display, display)
        display.fill(0xF800)
        self.assertTrue(_get_page(port, pump=multimer.pump).startswith(b"HTTP/1.1 200"))
        client = _Client(port, pump=multimer.pump)
        self.addCleanup(client.close)
        client.hello()
        client.until_crc(binascii.crc32(bytes(display._raw_buffer)))


class TestOnMicroPython(unittest.TestCase):
    def test_viper_runs_and_click(self):
        mp = _mprun.need_micropython(self)
        port = _free_port()
        env = dict(os.environ, MICROPYPATH=str(_mprun.LIB))
        proc = subprocess.Popen(
            [mp, str(_mprun.TESTS / "httpdisplay_server.py"), str(port), "8"],
            stdout=subprocess.PIPE,
            text=True,
            env=env,
        )
        try:
            crc = int(_line(proc, "crc").split()[1], 16)
            c = _Client(port)
            c.hello()
            c.sock.settimeout(5)
            op, payload = c.message()
            self.assertEqual(op, 2)
            c.apply(payload)
            # The top strips paint while the rest of the frame is still on its way.
            red = (8 * c.w + 8) * 2
            green = (35 * c.w + 52) * 2
            self.assertEqual(c.frame[red : red + 2], b"\x00\xf8")
            self.assertEqual(c.frame[green : green + 2], b"\x00\x00")
            c.until_crc(crc)
            # The picture's flat areas went as runs, the few-coloured
            # checks as a palette, and the varied rows raw.
            self.assertEqual(c.encodings, {0, 1, 3})
            c.send(["d", 60, 30, 1, 0, 1])
            self.assertEqual(_line(proc, "click"), "click 60 30")
            c.until_crc(int(_line(proc, "crc").split()[1], 16))
            c.close()
        finally:
            proc.kill()
            proc.wait()
            proc.stdout.close()

    @unittest.skipUnless(_has_pil, "Pillow decodes the JPEGs")
    def test_large_changes_as_jpeg_then_exact(self):
        mp = _mprun.need_micropython(self)
        port = _free_port()
        env = dict(os.environ, MICROPYPATH=str(_mprun.LIB))
        proc = subprocess.Popen(
            [mp, str(_mprun.TESTS / "httpdisplay_server.py"), str(port), "8", "jpeg"],
            stdout=subprocess.PIPE,
            text=True,
            env=env,
        )
        try:
            crc = int(_line(proc, "crc").split()[1], 16)
            c = _Client(port)
            c.hello()
            # The whole first picture is one JPEG, and once nothing changes
            # its tiles come again exactly.
            c.until_crc(crc)
            self.assertIn(2, c.encodings)
            c.close()
        finally:
            proc.kill()
            proc.wait()
            proc.stdout.close()

    @unittest.skipUnless(_has_pil, "Pillow decodes the stream's JPEGs")
    def test_video_player_gets_jpegs(self):
        mp = _mprun.need_micropython(self)
        port = _free_port()
        env = dict(os.environ, MICROPYPATH=str(_mprun.LIB))
        proc = subprocess.Popen(
            [mp, str(_mprun.TESTS / "httpdisplay_server.py"), str(port), "8"],
            stdout=subprocess.PIPE,
            text=True,
            env=env,
        )
        try:
            _line(proc, "crc")
            s = _connect(port)
            s.sendall(b"GET /display/stream.mjpg HTTP/1.1\r\nHost: x\r\n\r\n")
            s.settimeout(10)
            data = b""
            # The response's head, then the first part's.
            while data.count(b"\r\n\r\n") < 2:
                chunk = s.recv(65536)
                self.assertTrue(chunk, "the stream closed before its first picture")
                data += chunk
            head, _, rest = data.partition(b"\r\n\r\n")
            self.assertTrue(head.startswith(b"HTTP/1.1 200"), head)
            self.assertIn(b"multipart/x-mixed-replace; boundary=frame", head)
            part, _, rest = rest.partition(b"\r\n\r\n")
            self.assertIn(b"--frame", part)
            n = int(part.split(b"Content-Length:")[1].split(b"\r\n")[0])
            while len(rest) < n:
                chunk = s.recv(65536)
                self.assertTrue(chunk, "the stream closed in the middle of a picture")
                rest += chunk
            s.close()
            from io import BytesIO

            from PIL import Image

            img = Image.open(BytesIO(rest[:n])).convert("RGB")
            self.assertEqual(img.size, (100, 60))
            # The red rectangle and the black around it survive the JPEG.
            r, g, b = img.getpixel((25, 15))
            self.assertTrue(r > 200 and g < 50 and b < 50, (r, g, b))
            self.assertTrue(max(img.getpixel((2, 40))) < 30)
        finally:
            proc.kill()
            proc.wait()
            proc.stdout.close()


if __name__ == "__main__":
    unittest.main()
