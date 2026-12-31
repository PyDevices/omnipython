# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""httpserver: one port, a path per service, and the pieces services share.

The server runs as webserver_server.py under CPython and under unix
MicroPython, and the same requests go to each.
"""

import base64
import hashlib
import os
import socket
import subprocess
import sys
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import _env  # noqa: F401
import _mprun
import httpserver


class WebSocketAccept(unittest.TestCase):
    def test_adafruit_sha1_when_builtin_hashlib_lacks_it(self):
        def unavailable(_algorithm, _data):
            raise ValueError("SHA-1 unavailable")

        fallback = mock.Mock(wraps=hashlib.new)
        with mock.patch.object(httpserver, "hashlib", SimpleNamespace(new=unavailable)), \
                mock.patch.dict(sys.modules, {"adafruit_hashlib": SimpleNamespace(new=fallback)}):
            self.assertEqual(httpserver.ws_accept("dGhlIHNhbXBsZSBub25jZQ=="), b"s3pPLMBiTxaQ9kYGzzhZRbK+xOo=")
        fallback.assert_called_once_with("sha1", b"dGhlIHNhbXBsZSBub25jZQ==258EAFA5-E914-47DA-95CA-C5AB0DC85B11")


class Imports(unittest.TestCase):
    def _check(self, interpreter):
        # The checkout should be the only OmniPython copy the import check sees.
        flags = ["-S"] if interpreter == sys.executable else []
        result = _mprun.run(
            [interpreter, *flags, "-c", """
import httpserver
import omnipython
import inputevents
import netsockets
import boardssdp

assert httpserver.PORT == 80
assert "httpserver" not in dir(omnipython)
try:
    import boardweb
except ImportError:
    pass
else:
    raise AssertionError("boardweb still imports")
"""],
            timeout=10,
            env={"MICROPYPATH": str(_mprun.LIB)},
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_imports_on_cpython(self):
        self._check(sys.executable)

    def test_imports_on_micropython(self):
        self._check(_mprun.need_micropython(self))


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _connect(port, timeout=10):
    t0 = time.time()
    while True:
        try:
            return socket.create_connection(("127.0.0.1", port), timeout=5)
        except OSError:
            if time.time() - t0 > timeout:
                raise
            time.sleep(0.05)


def _ask(port, raw):
    s = _connect(port)
    s.sendall(raw)
    data = b""
    while True:
        chunk = s.recv(4096)
        if not chunk:
            break
        data += chunk
    s.close()
    head, _, body = data.partition(b"\r\n\r\n")
    return head.split(b"\r\n"), body


def _get(port, path):
    return _ask(port, b"GET %s HTTP/1.1\r\nHost: x\r\n\r\n" % path.encode())


def _masked(payload, opcode=1):
    mask = b"\x01\x02\x03\x04"
    return bytes((0x80 | opcode, 0x80 | len(payload))) + mask + bytes(b ^ mask[i & 3] for i, b in enumerate(payload))


class _Served:
    """The requests every interpreter must answer the same way."""

    def start_server(self, interpreter, env):
        self.port = _free_port()
        self.proc = subprocess.Popen(
            [interpreter, str(_mprun.TESTS / "webserver_server.py"), str(self.port), "20"],
            stdout=subprocess.PIPE,
            text=True,
            env=env,
        )
        line = self.proc.stdout.readline()
        if line.strip() != "ready":
            self.proc.kill()
            raise AssertionError("the server didn't start: %r" % line)

    def tearDown(self):
        self.proc.kill()
        self.proc.wait()
        self.proc.stdout.close()

    def test_the_list_names_each_titled_service(self):
        head, body = _get(self.port, "/")
        self.assertEqual(head[0], b"HTTP/1.1 200 OK")
        self.assertIn(b'<a href="/echo/">Echo &lt;one&gt;</a>', body)
        self.assertNotIn(b"/quiet", body, "a service without a title stays off the list")

    def test_a_bare_path_goes_to_its_folder(self):
        head, _ = _get(self.port, "/echo?x=1")
        self.assertEqual(head[0], b"HTTP/1.1 301 Moved Permanently")
        self.assertIn(b"Location: /echo/?x=1", head)

    def test_paths_queries_and_forms(self):
        _, body = _get(self.port, "/echo/a%20b?x=1&y=a+b%21")
        self.assertEqual(body, b"GET /a b x=1,y=a b! ")
        _, body = _ask(self.port, b"POST /echo/f HTTP/1.1\r\nContent-Length: 9\r\n\r\nk=v%26w&z")
        self.assertEqual(body, b"POST /f  k=v&w,z=")
        _, body = _get(self.port, "/quiet/")
        self.assertEqual(body, b"shh")

    def test_wifi_portal_shares_the_listener_and_releases_its_route(self):
        self.assertEqual(_get(self.port, "/captive/on")[1], b"ok")
        self.assertEqual(_get(self.port, "/portal/start")[1], b"ok")
        for path in ("/", "/hotspot-detect.html", "/setup/"):
            head, body = _get(self.port, path)
            self.assertEqual(head[0], b"HTTP/1.1 200 OK")
            self.assertIn(b"action=/setup/join", body)
            self.assertNotIn(b"hotspot password", body)
        self.assertEqual(_get(self.port, "/quiet/")[1], b"shh")
        form = b"other=Guest+%26+Co&password=a%2Bb"
        post = b"POST /setup/join HTTP/1.1\r\nContent-Length: %d\r\n\r\n" % len(form) + form
        head, body = _ask(self.port, post)
        self.assertEqual(head[0], b"HTTP/1.1 200 OK")
        self.assertIn(b"Joining Guest &amp; Co", body)
        self.assertNotIn(b"a+b", body)
        self.assertEqual(_ask(self.port, post)[0][0], b"HTTP/1.1 503 Service Unavailable")
        self.assertEqual(_get(self.port, "/portal/stop")[1], b"('Guest & Co', 'a+b', True)")
        self.assertEqual(_get(self.port, "/")[1], b"captive /")

    def test_wifi_portal_redirects_android_probes_to_the_board(self):
        self.assertEqual(_get(self.port, "/portal/start")[1], b"ok")
        for path, host in (
            (b"/generate_204", b"connectivitycheck.gstatic.com"),
            (b"/gen_204", b"www.google.com"),
        ):
            with self.subTest(path=path, host=host):
                head, body = _ask(self.port, b"GET %s HTTP/1.1\r\nHost: %s\r\n\r\n" % (path, host))
                self.assertEqual(head[0], b"HTTP/1.1 302 Found")
                self.assertIn(b"Location: http://127.0.0.1:%d/setup/" % self.port, head)
                self.assertEqual(body, b"")
        head, body = _get(self.port, "/setup/")
        self.assertEqual(head[0], b"HTTP/1.1 200 OK")
        self.assertIn(b"action=/setup/join", body)
        self.assertEqual(_get(self.port, "/portal/stop")[1], b"None")

    def test_wifi_portal_reuses_an_exact_setup_route(self):
        self.assertEqual(_get(self.port, "/portal/owned")[1], b"ok")
        self.assert_setup_redirect()
        self.assertEqual(_get(self.port, "/setup/")[1], b"shh")
        self.assertEqual(_get(self.port, "/portal/stop")[1], b"None")
        self.assertEqual(_get(self.port, "/setup/")[1], b"shh")

    def test_wifi_portal_refuses_a_child_setup_route(self):
        self.assertEqual(_get(self.port, "/captive/on")[1], b"ok")
        head, body = _get(self.port, "/portal/child")
        self.assertEqual(head[0], b"HTTP/1.1 500 Internal Server Error")
        self.assertEqual(body, b"Wi-Fi setup cannot start: /setup/spotify is served by quiet")
        self.assertEqual(_get(self.port, "/generate_204")[1], b"captive /generate_204")
        self.assertEqual(_get(self.port, "/setup/spotify/")[1], b"shh")

    def test_captive_hotspot_polls_dns_and_releases_its_resources(self):
        self.assertEqual(_get(self.port, "/captive/on")[1], b"ok")
        self.assertEqual(_get(self.port, "/portal/hotspot")[1], b"ok")
        self.assert_setup_redirect()
        self.assertEqual(_get(self.port, "/setup/")[1], b"shh")
        self.assertEqual(_get(self.port, "/portal/hotspot-stop")[1], b"True")
        self.assertEqual(_get(self.port, "/generate_204")[1], b"captive /generate_204")
        self.assertEqual(_get(self.port, "/setup/")[1], b"shh")

    def assert_setup_redirect(self):
        head, _ = _get(self.port, "/generate_204")
        self.assertEqual(head[0], b"HTTP/1.1 302 Found")
        self.assertIn(b"Location: http://127.0.0.1:%d/setup/" % self.port, head)

    def test_wifi_portal_leaves_a_replacement_captive_handler_in_place(self):
        self.assertEqual(_get(self.port, "/portal/start")[1], b"ok")
        self.assertEqual(_get(self.port, "/captive/on")[1], b"ok")
        self.assertEqual(_get(self.port, "/portal/stop")[1], b"None")
        self.assertEqual(_get(self.port, "/")[1], b"captive /")

    def test_wifi_portal_rejects_submissions_from_other_networks(self):
        self.assertEqual(_get(self.port, "/portal/other-network")[1], b"ok")
        for name in ("join", "forget", "scan"):
            post = b"POST /setup/%s HTTP/1.1\r\nContent-Length: 0\r\n\r\n" % name.encode()
            self.assertEqual(_ask(self.port, post)[0][0], b"HTTP/1.1 403 Forbidden")
        self.assertEqual(_get(self.port, "/portal/stop")[1], b"None")

    def test_what_nobody_serves(self):
        self.assertEqual(_get(self.port, "/nothing")[0][0], b"HTTP/1.1 404 Not Found")
        self.assertEqual(_get(self.port, "/echoes/")[0][0], b"HTTP/1.1 404 Not Found", "a path is matched whole, not as a prefix of a word")

    def test_captive_answers_unmatched_paths_until_cleared(self):
        self.assertEqual(_get(self.port, "/captive/on")[1], b"ok")
        for path in ("/", "/generate_204", "/hotspot-detect.html", "/connecttest.txt", "/elsewhere"):
            with self.subTest(path=path):
                head, body = _get(self.port, path)
                self.assertEqual(head[0], b"HTTP/1.1 200 OK")
                self.assertEqual(body, b"captive " + path.encode())
        self.assertEqual(_get(self.port, "/quiet")[0][0], b"HTTP/1.1 301 Moved Permanently")
        self.assertEqual(_get(self.port, "/quiet/")[1], b"shh")
        self.assertEqual(_get(self.port, "/captive/off")[1], b"ok")
        self.assertEqual(_get(self.port, "/elsewhere")[0][0], b"HTTP/1.1 404 Not Found")
        self.assertIn(b'<a href="/echo/">', _get(self.port, "/")[1])

    def test_captive_can_be_the_only_handler(self):
        self.assertEqual(_get(self.port, "/captive/alone")[1], b"ok")
        self.assertEqual(_get(self.port, "/")[1], b"captive /")
        self.assertEqual(_get(self.port, "/clear")[1], b"captive /clear")
        # With no routes and no captive handler left, the server stops.
        with self.assertRaises(OSError):
            _connect(self.port, timeout=1).close()

    def assert_announced_pages(self):
        head, body = _get(self.port, "/description.xml")
        self.assertEqual(head[0], b"HTTP/1.1 200 OK")
        self.assertIn(b"<friendlyName>Announced board</friendlyName>", body)
        head, body = _get(self.port, "/")
        self.assertEqual(head[0], b"HTTP/1.1 200 OK")
        self.assertIn(b"Nothing is served yet", body)

    def test_announced_pages_survive_removing_the_last_route(self):
        self.assertEqual(_get(self.port, "/captive/announce")[1], b"ok")
        self.assertEqual(_get(self.port, "/captive/remove")[1], b"ok")
        self.assert_announced_pages()

    def test_announced_pages_survive_clearing_the_last_captive_handler(self):
        self.assertEqual(_get(self.port, "/captive/announce")[1], b"ok")
        self.assertEqual(_get(self.port, "/captive/alone")[1], b"ok")
        self.assertEqual(_get(self.port, "/clear")[1], b"captive /clear")
        self.assert_announced_pages()

    def _check_authorize(self, path, credentials, allowed):
        request = b"GET %s HTTP/1.1\r\nHost: x\r\n" % path
        if credentials is not None:
            request += b"Authorization: " + credentials + b"\r\n"
        head, body = _ask(self.port, request + b"\r\n")
        if allowed:
            self.assertEqual(head[0], b"HTTP/1.1 200 OK")
            self.assertEqual(body, b"authorized")
        else:
            self.assertEqual(head[0], b"HTTP/1.1 401 Unauthorized")
            self.assertTrue(any(h.startswith(b"WWW-Authenticate: Basic ") for h in head), head)
        self.assertEqual(_get(self.port, "/guard/result")[1], b"True" if allowed else b"False")

    def test_authorize_requires_the_configured_password(self):
        correct = base64.b64encode(b"user:board:pass")
        self._check_authorize(b"/guard/password", b"basic " + correct, True)
        for credentials in (None, b"Basic " + base64.b64encode(b"user:wrong"), b"Basic %%%", b"Basic " + correct + b"!", b"Bearer " + correct):
            with self.subTest(credentials=credentials):
                self._check_authorize(b"/guard/password", credentials, False)

    def test_authorize_without_password_uses_the_route_boot_window(self):
        for elapsed, allowed in ((0, True), (899, True), (900, False), (901, False)):
            with self.subTest(elapsed=elapsed):
                self._check_authorize(b"/guard/open?elapsed=%d" % elapsed, None, allowed)

    def test_a_service_that_raises_answers_500_and_the_server_goes_on(self):
        self.assertEqual(_get(self.port, "/echo/boom")[0][0], b"HTTP/1.1 500 Internal Server Error")
        self.assertEqual(_get(self.port, "/quiet/")[1], b"shh")

    def test_limits(self):
        head, _ = _ask(self.port, b"POST /echo/ HTTP/1.1\r\nContent-Length: 100000\r\n\r\n")
        self.assertEqual(head[0], b"HTTP/1.1 413 Content Too Large")
        head, _ = _ask(self.port, b"GET /echo/ HTTP/1.1\r\nX: " + b"a" * 5000 + b"\r\n\r\n")
        self.assertEqual(head[0], b"HTTP/1.1 400 Bad Request")

    def test_websocket(self):
        s = _connect(self.port)
        key = base64.b64encode(os.urandom(16))
        s.sendall(b"GET /echo/ws HTTP/1.1\r\nHost: x\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: " + key + b"\r\nSec-WebSocket-Version: 13\r\n\r\n")
        buf = b""
        while b"\r\n\r\n" not in buf:
            buf += s.recv(1024)
        head, _, buf = buf.partition(b"\r\n\r\n")
        self.assertTrue(head.startswith(b"HTTP/1.1 101"))
        self.assertIn(b"Sec-WebSocket-Accept: " + httpserver.ws_accept(key), head)
        s.sendall(_masked(b"ping me", 9) + _masked(b"hello"))
        want = httpserver.ws_header(7, httpserver.PONG) + b"ping me" + httpserver.ws_header(5, httpserver.TEXT) + b"HELLO"
        while len(buf) < len(want):
            buf += s.recv(1024)
        self.assertEqual(buf, want)
        s.sendall(_masked(b"", 8))
        self.assertEqual(s.recv(16), httpserver.ws_header(0, httpserver.CLOSE))
        self.assertEqual(self.proc.stdout.readline().strip(), "ws closed")
        s.close()


class OnCPython(_Served, unittest.TestCase):
    def setUp(self):
        env = dict(os.environ, PYTHONPATH=str(_mprun.LIB) + os.pathsep + os.environ.get("PYTHONPATH", ""))
        self.start_server(sys.executable, env)


class OnMicroPython(_Served, unittest.TestCase):
    def setUp(self):
        mp = _mprun.need_micropython(self)
        self.start_server(mp, dict(os.environ, MICROPYPATH=str(_mprun.LIB)))


class Accepting(unittest.TestCase):
    def _check(self, interpreter):
        result = _mprun.run(
            [interpreter, "webserver_server.py", str(_free_port()), "--check-accept"],
            timeout=10,
            env={"MICROPYPATH": str(_mprun.LIB)},
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.strip(), "accept checks passed")

    def test_aborted_clients_and_closed_listener_on_cpython(self):
        self._check(sys.executable)

    def test_aborted_clients_and_closed_listener_on_micropython(self):
        self._check(_mprun.need_micropython(self))


class PortFallback(unittest.TestCase):
    def _check(self, interpreter):
        with socket.socket() as busy:
            busy.bind(("127.0.0.1", 0))
            busy.listen(1)
            result = _mprun.run(
                [interpreter, "webserver_server.py", str(busy.getsockname()[1]), "--check-fallback"],
                timeout=10,
                env={"MICROPYPATH": str(_mprun.LIB)},
            )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.strip(), "port fallback checks passed")

    def test_default_port_fallback_on_cpython(self):
        self._check(sys.executable)

    def test_default_port_fallback_on_micropython(self):
        self._check(_mprun.need_micropython(self))


class Descriptions(unittest.TestCase):
    """ssdp's entries and the board's own are served from the board's one server."""

    def setUp(self):
        import boardssdp

        self.ssdp = boardssdp
        self.port = _free_port()
        self.srv = httpserver.start(self.port)
        self.entry = boardssdp.Entry(None, "Peer", None, "medialink", None, "/description.xml", None, None)
        self.board = boardssdp.Entry(None, "Board", "/", "board", self.port, "/description.xml", None, None)
        self._entries = boardssdp.entries
        boardssdp.entries = lambda: [self.entry]
        self.route = httpserver.route("/ssdp", boardssdp._describe)
        self.srv._entry = self.board

    def tearDown(self):
        self.ssdp.entries = self._entries
        self.srv._entry = None
        self.srv.close()

    def _fetch(self, path):
        import threading
        from multimer import pump

        got = []
        t = threading.Thread(target=lambda: got.append(_get(self.port, path)))
        t.start()
        while t.is_alive():
            pump()
            time.sleep(0.01)
        return got[0]

    def test_route_url_works_without_discovery(self):
        from unittest.mock import patch

        with patch.dict(sys.modules, {"boardssdp": None}):
            self.assertEqual(self.route.url, "http://localhost:%d/ssdp/" % self.port)

    def test_one_service_opens_from_the_board_page(self):
        route = httpserver.route("/only", lambda req: req.reply("only"), title="Only")
        try:
            head, _ = self._fetch("/")
            self.assertEqual(head[0], b"HTTP/1.1 302 Found")
            self.assertIn(b"Location: /only/", head)
        finally:
            route.remove()

    def test_an_entry_without_a_server_of_its_own(self):
        self.assertEqual(self.entry.location("10.0.0.5"), "http://10.0.0.5:%d/ssdp/%s.xml" % (self.port, self.entry.uuid))
        head, body = self._fetch("/ssdp/%s.xml" % self.entry.uuid)
        self.assertEqual(head[0], b"HTTP/1.1 200 OK")
        self.assertIn(b"<friendlyName>Peer</friendlyName>", body)
        self.assertEqual(self._fetch("/ssdp/nobody.xml")[0][0], b"HTTP/1.1 404 Not Found")

    def test_the_board_once_pointing_at_the_list(self):
        head, body = self._fetch("/description.xml")
        self.assertEqual(head[0], b"HTTP/1.1 200 OK")
        self.assertIn(b"<presentationURL>http://x/</presentationURL>", body)


class Starting(unittest.TestCase):
    def test_a_request_before_the_first_route_waits_for_it(self):
        from multimer import pump

        port = _free_port()
        srv = httpserver.start(port)
        try:
            client = socket.create_connection(("127.0.0.1", port), timeout=2)
            client.sendall(b"GET /late/ HTTP/1.1\r\nHost: x\r\n\r\n")
            for _ in range(5):
                srv.poll()
                pump()
                time.sleep(0.01)
            route = httpserver.route("/late", lambda req: req.reply("here"))
            got = b""
            client.settimeout(0.05)
            end = time.time() + 3
            while b"here" not in got and time.time() < end:
                srv.poll()
                try:
                    got += client.recv(4096)
                except socket.timeout:
                    pass
            client.close()
            self.assertTrue(got.startswith(b"HTTP/1.1 200 OK"), got[:40])
            route.remove()
            self.assertIsNone(httpserver.server())
        finally:
            srv.close()

    def test_announcing_before_any_route_answers_the_board_page(self):
        import boardssdp

        port = _free_port()
        srv = httpserver.start(port)
        entry = boardssdp.Entry(None, "Board", "/", "board", port, "/description.xml", None, None)
        srv._entry = entry
        try:
            with mock.patch.object(boardssdp, "advertise", return_value=entry):
                # announce() returns the entry that is there, and lets the board's own page answer.
                self.assertIs(httpserver.announce(), entry)
            self.assertFalse(srv._waiting_for_handler)
            client = socket.create_connection(("127.0.0.1", port), timeout=2)
            client.sendall(b"GET / HTTP/1.1\r\nHost: x\r\n\r\n")
            got = b""
            client.settimeout(0.05)
            end = time.time() + 3
            while b"Nothing is served yet" not in got and time.time() < end:
                srv.poll()
                try:
                    got += client.recv(4096)
                except socket.timeout:
                    pass
            client.close()
            self.assertTrue(got.startswith(b"HTTP/1.1 200 OK"), got[:40])
        finally:
            srv._entry = None
            srv.close()


class Sleeping(unittest.TestCase):
    """Where the stack says when a browser connects, an idle server runs no timer."""

    def test_the_timer_runs_only_while_a_request_is_held(self):
        heard = []
        real = httpserver._on_connect

        def on_connect(pool, sock, callback):
            heard.append(callback)
            return True

        httpserver._on_connect = on_connect
        try:
            port = _free_port()
            srv = httpserver.start(port)
        finally:
            httpserver._on_connect = real
        route = httpserver.route("/hi", lambda req: req.reply("hello"))
        try:
            self.assertIsNone(srv._timer)
            client = socket.create_connection(("127.0.0.1", port), timeout=2)
            time.sleep(0.05)  # the stack calls back once the connection is queued
            heard[0](None)
            self.assertIsNotNone(srv._timer)
            client.sendall(b"GET /hi/ HTTP/1.1\r\nHost: x\r\n\r\n")
            got = b""
            client.settimeout(0.05)
            end = time.time() + 3
            while b"hello" not in got and time.time() < end:
                srv.poll()
                try:
                    got += client.recv(4096)
                except socket.timeout:
                    pass
            client.close()
            self.assertTrue(got.startswith(b"HTTP/1.1 200 OK"), got[:40])
            srv.poll()
            self.assertIsNone(srv._timer)
        finally:
            route.remove()


class Pieces(unittest.TestCase):
    def test_ws_parse(self):
        frame = _masked(b"abc")
        self.assertEqual(httpserver.ws_parse(frame), (1, b"abc", len(frame)))
        self.assertIsNone(httpserver.ws_parse(frame[:-1]))
        self.assertIs(httpserver.ws_parse(_masked(b"x" * 100), limit=10), False)
        big = httpserver.ws_header(70000) + b"z" * 70000
        self.assertEqual(httpserver.ws_parse(big, limit=100000)[1], b"z" * 70000)

    def test_unquote_keeps_a_stray_percent(self):
        self.assertEqual(httpserver.unquote("100%"), "100%")
        self.assertEqual(httpserver.unquote("%e2%82%ac+x"), "€ x")

    def test_mjpeg_part(self):
        self.assertEqual(httpserver.mjpeg_part(12), b"\r\n--frame\r\nContent-Type: image/jpeg\r\nContent-Length: 12\r\n\r\n")


if __name__ == "__main__":
    unittest.main()
