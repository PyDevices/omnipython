# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""A TV reads the media server's description, browses its folders and fetches a file, while it's polled."""
import os
import shutil
import socket
import sys
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "lib"))

from castdisplay import dlna, mediaserver  # noqa: E402

BROWSE = (
    '<?xml version="1.0"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body>'
    '<u:Browse xmlns:u="urn:schemas-upnp-org:service:ContentDirectory:1">'
    "<ObjectID>%s</ObjectID><BrowseFlag>%s</BrowseFlag><Filter>*</Filter>"
    "<StartingIndex>0</StartingIndex><RequestedCount>20</RequestedCount><SortCriteria></SortCriteria>"
    "</u:Browse></s:Body></s:Envelope>"
)


def _ask(port, request):
    s = socket.create_connection(("127.0.0.1", port), timeout=5)
    s.sendall(request)
    reply = b""
    while True:
        chunk = s.recv(65536)
        if not chunk:
            break
        reply += chunk
    s.close()
    head, _, body = reply.partition(b"\r\n\r\n")
    return head.decode(), body


def _get(port, path):
    return _ask(port, ("GET %s HTTP/1.1\r\nHost: x\r\n\r\n" % path).encode())


def _browse(port, oid, flag="BrowseDirectChildren"):
    body = (BROWSE % (oid, flag)).encode()
    head = (
        "POST /cds/control HTTP/1.1\r\nHost: x\r\nContent-Type: text/xml; charset=\"utf-8\"\r\n"
        'SOAPACTION: "urn:schemas-upnp-org:service:ContentDirectory:1#Browse"\r\nContent-Length: %d\r\n\r\n' % len(body)
    ).encode()
    # The body comes in a second send, as a TV's often does.
    s = socket.create_connection(("127.0.0.1", port), timeout=5)
    s.sendall(head)
    time.sleep(0.05)
    s.sendall(body)
    reply = b""
    while True:
        chunk = s.recv(65536)
        if not chunk:
            break
        reply += chunk
    s.close()
    h, _, b = reply.partition(b"\r\n\r\n")
    return h.decode(), b.decode()


def _result(body):
    # The DIDL-Lite inside a Browse answer, unescaped.
    didl = dlna._tag(body, "Result")
    return didl.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"').replace("&amp;", "&")


class MediaServerTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)
        self.music = os.path.join(self.root, "music")
        os.makedirs(os.path.join(self.music, "Albums"))
        self.song = os.path.join(self.music, "Quiet Chord.mp3")
        self.data = bytes(range(256)) * 200
        with open(self.song, "wb") as f:
            f.write(self.data)
        with open(os.path.join(self.music, "notes.txt"), "w") as f:
            f.write("not media")
        self.server = mediaserver.MediaServer("Test board", port=0)
        self.addCleanup(self.server.close)
        self.server.share_folder(self.music, "Music")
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

    def test_the_description_names_the_server_and_its_services(self):
        head, body = _get(self.server.port, mediaserver.DESCRIPTION)
        self.assertIn("200 OK", head)
        text = body.decode()
        self.assertIn("<friendlyName>Test board</friendlyName>", text)
        self.assertIn(mediaserver.MEDIA_SERVER, text)
        self.assertIn(mediaserver.CONTENT_DIRECTORY, text)
        self.assertIn("<UDN>uuid:%s</UDN>" % self.server.uuid, text)
        head, body = _get(self.server.port, "/cds.xml")
        self.assertIn("200 OK", head)
        self.assertIn(b"<name>Browse</name>", body)

    def test_the_root_lists_the_shared_folders(self):
        head, body = _browse(self.server.port, "0")
        self.assertIn("200 OK", head)
        didl = _result(body)
        self.assertIn('<container id="1" parentID="0"', didl)
        self.assertIn("<dc:title>Music</dc:title>", didl)
        self.assertEqual(dlna._tag(body, "TotalMatches"), "1")

    def test_a_folder_lists_its_folders_then_its_media(self):
        head, body = _browse(self.server.port, "1")
        didl = _result(body)
        self.assertIn('<container id="1/Albums"', didl)
        self.assertIn("<dc:title>Quiet Chord</dc:title>", didl)
        self.assertIn("object.item.audioItem.musicTrack", didl)
        self.assertNotIn("notes", didl)  # not media
        self.assertLess(didl.index("Albums"), didl.index("Quiet Chord"))
        self.assertEqual(dlna._tag(body, "TotalMatches"), "2")
        self.assertEqual(self.server.browses, 1)

    def test_a_listed_file_comes_back_whole(self):
        _, body = _browse(self.server.port, "1")
        didl = _result(body)
        url = didl[didl.index("<res ") :].split(">", 1)[1].split("<", 1)[0].replace("&amp;", "&")
        path = url.split("/", 3)[3]
        head, got = _get(self.server.port, "/" + path)
        self.assertIn("200 OK", head)
        self.assertIn("audio/mpeg", head)
        self.assertEqual(got, self.data)

    def test_a_file_shared_alone_is_listed_at_the_top(self):
        self.server.share_file(self.song, "Song")
        _, body = _browse(self.server.port, "0")
        didl = _result(body)
        self.assertIn('<item id="f%s"' % self.song, didl)
        self.assertEqual(dlna._tag(body, "TotalMatches"), "2")

    def test_nothing_outside_a_shared_folder_is_offered(self):
        for oid in ("1/../..", "1/Albums/../../..", "7", "fx/etc/passwd"):
            head, body = _browse(self.server.port, oid)
            self.assertIn("500", head, oid)
            self.assertIn("<errorCode>701</errorCode>", body, oid)
        head, _ = _get(self.server.port, "/1/notes.txt")
        self.assertIn("404", head)

    def test_an_action_it_does_not_do_is_refused(self):
        body = b"<x/>"
        head = (
            "POST /cds/control HTTP/1.1\r\nHost: x\r\nSOAPACTION: \"%s#Search\"\r\nContent-Length: %d\r\n\r\n" % (mediaserver.CONTENT_DIRECTORY, len(body))
        ).encode()
        head, reply = _ask(self.server.port, head + body)
        self.assertIn("500", head)
        self.assertIn(b"<errorCode>401</errorCode>", reply)

    def test_unshare_all_offers_nothing(self):
        self.server.unshare_all()
        _, body = _browse(self.server.port, "0")
        self.assertEqual(dlna._tag(body, "TotalMatches"), "0")


if __name__ == "__main__":
    unittest.main()
