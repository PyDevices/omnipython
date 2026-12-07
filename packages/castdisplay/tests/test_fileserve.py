# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""A renderer fetches a shared file, whole or a range of it, while the server is polled."""
import os
import socket
import sys
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "lib"))

from castdisplay import dlna, fileserve  # noqa: E402


def _get(port, path, headers=""):
    s = socket.create_connection(("127.0.0.1", port), timeout=5)
    s.sendall(("GET %s HTTP/1.1\r\nHost: x\r\n%s\r\n" % (path, headers)).encode())
    reply = b""
    while True:
        chunk = s.recv(65536)
        if not chunk:
            break
        reply += chunk
    s.close()
    head, _, body = reply.partition(b"\r\n\r\n")
    return head.decode(), body


class FileServeTest(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=" my clip.mp4")
        self.data = bytes(range(256)) * 400  # 100 KB, more than one poll's budget
        os.write(fd, self.data)
        os.close(fd)
        self.addCleanup(os.remove, self.path)
        self.server = fileserve.FileServer(port=0)
        self.addCleanup(self.server.close)
        self.stop = False
        self.poller = threading.Thread(target=self._poll, daemon=True)
        self.poller.start()
        self.addCleanup(self._end)

    def _poll(self):
        while not self.stop:
            self.server.poll()
            time.sleep(0.002)

    def _end(self):
        self.stop = True
        self.poller.join(2)

    def test_a_shared_file_comes_back_whole(self):
        key = self.server.share(self.path)
        self.assertTrue(key.startswith("/1/") and "%20my%20clip.mp4" in key, key)
        self.assertEqual(self.server.share(self.path), key, "sharing again gives the same path")
        head, body = _get(self.server.port, key)
        self.assertIn("200 OK", head)
        self.assertIn("Content-Type: video/mp4", head)
        self.assertEqual(body, self.data)
        self.assertEqual(self.server.stats()["requests"], 1)

    def test_a_range_comes_back_as_206(self):
        key = self.server.share(self.path)
        head, body = _get(self.server.port, key, "Range: bytes=1000-\r\ngetcontentFeatures.dlna.org: 1\r\n")
        self.assertIn("206 Partial Content", head)
        self.assertIn("Content-Range: bytes 1000-%d/%d" % (len(self.data) - 1, len(self.data)), head)
        self.assertIn("contentFeatures.dlna.org: DLNA.ORG_OP=01", head)
        self.assertEqual(body, self.data[1000:])
        head, body = _get(self.server.port, key, "Range: bytes=-10\r\n")
        self.assertEqual(body, self.data[-10:])

    def test_only_shared_files_are_served(self):
        head, body = _get(self.server.port, "/1/" + os.path.basename(self.path))
        self.assertIn("404", head)
        key = self.server.share(self.path)
        self.server.unshare(key)
        head, _ = _get(self.server.port, key)
        self.assertIn("404", head)

    def test_a_range_outside_the_file_is_refused(self):
        key = self.server.share(self.path)
        head, _ = _get(self.server.port, key, "Range: bytes=999999-\r\n")
        self.assertIn("416", head)

    def test_quote_round_trips(self):
        for name in ("clip.mp4", "my clip.mp4", "café & co.mkv"):
            self.assertEqual(fileserve.unquote(fileserve.quote(name)), name)


class PositionTest(unittest.TestCase):
    def test_upnp_times_in_seconds(self):
        self.assertEqual(dlna.seconds("0:01:05"), 65)
        self.assertEqual(dlna.seconds("1:00:00.500"), 3600)
        self.assertEqual(dlna.seconds("NOT_IMPLEMENTED"), 0)
        self.assertEqual(dlna.seconds(None), 0)


if __name__ == "__main__":
    unittest.main()
