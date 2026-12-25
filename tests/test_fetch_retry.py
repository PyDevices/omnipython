# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Offline planted-fault tests for pinned third-party source fetches."""

import io
import os
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

import test_bledev_hid
import test_midiports
from _fetch import fetch_bytes


def _http_error(url, code, reason):
    return urllib.error.HTTPError(url, code, reason, hdrs=None, fp=io.BytesIO(b""))


class _FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def read(self):
        return self._payload

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class FetchBytesRetry(unittest.TestCase):
    URL = "https://example.invalid/pinned/file.py"

    def test_503_twice_then_succeeds(self):
        side_effect = [
            _http_error(self.URL, 503, "Backend.max_conn reached"),
            _http_error(self.URL, 503, "Backend.max_conn reached"),
            _FakeResponse(b"ok"),
        ]
        with (
            mock.patch("urllib.request.urlopen", side_effect=side_effect) as urlopen_mock,
            mock.patch("time.sleep") as sleep_mock,
        ):
            self.assertEqual(fetch_bytes(self.URL), b"ok")
        self.assertEqual(urlopen_mock.call_count, 3)
        self.assertEqual([call.args[0] for call in sleep_mock.call_args_list], [2, 4])

    def test_429_and_transient_network_errors_retry(self):
        for error in (
            _http_error(self.URL, 429, "Too Many Requests"),
            urllib.error.URLError("temporary failure in name resolution"),
            TimeoutError("timed out"),
            ConnectionResetError("connection reset by peer"),
        ):
            with self.subTest(error=type(error).__name__):
                with (
                    mock.patch("urllib.request.urlopen", side_effect=[error, _FakeResponse(b"ok")]) as urlopen_mock,
                    mock.patch("time.sleep") as sleep_mock,
                ):
                    self.assertEqual(fetch_bytes(self.URL), b"ok")
                self.assertEqual(urlopen_mock.call_count, 2)
                self.assertEqual([call.args[0] for call in sleep_mock.call_args_list], [2])

    def test_persistent_503_raises_last_error_after_retries(self):
        side_effect = [
            _http_error(self.URL, 503, "attempt 1"),
            _http_error(self.URL, 503, "attempt 2"),
            _http_error(self.URL, 503, "attempt 3"),
            _http_error(self.URL, 503, "Backend.max_conn reached"),
        ]
        with (
            mock.patch("urllib.request.urlopen", side_effect=side_effect) as urlopen_mock,
            mock.patch("time.sleep") as sleep_mock,
            self.assertRaises(urllib.error.HTTPError) as ctx,
        ):
            fetch_bytes(self.URL)
        self.assertEqual(ctx.exception.code, 503)
        self.assertEqual(ctx.exception.reason, "Backend.max_conn reached")
        self.assertEqual(urlopen_mock.call_count, 4)
        self.assertEqual([call.args[0] for call in sleep_mock.call_args_list], [2, 4, 8])

    def test_404_raises_on_first_call_with_no_retry(self):
        with (
            mock.patch("urllib.request.urlopen", side_effect=_http_error(self.URL, 404, "Not Found")) as urlopen_mock,
            mock.patch("time.sleep") as sleep_mock,
            self.assertRaises(urllib.error.HTTPError) as ctx,
        ):
            fetch_bytes(self.URL)
        self.assertEqual(ctx.exception.code, 404)
        self.assertEqual(urlopen_mock.call_count, 1)
        sleep_mock.assert_not_called()


class MidiportsFetchRetry(unittest.TestCase):
    URL = test_midiports.ADAFRUIT_PREFIX + "1.5.2/adafruit_midi/__init__.py"

    def _env(self, require_network):
        env = dict(os.environ)
        if require_network is None:
            env.pop("OMNIPYTHON_REQUIRE_NETWORK", None)
        else:
            env["OMNIPYTHON_REQUIRE_NETWORK"] = require_network
        return env

    def test_503_twice_then_succeeds(self):
        side_effect = [
            _http_error(self.URL, 503, "Backend.max_conn reached"),
            _http_error(self.URL, 503, "Backend.max_conn reached"),
            _FakeResponse(b"# midi ok\n"),
        ]
        urls = [("adafruit_midi/__init__.py", self.URL)]
        with (
            tempfile.TemporaryDirectory() as scratch,
            mock.patch.object(test_midiports, "_fetched", None),
            mock.patch.object(test_midiports, "_adafruit_urls", return_value=urls),
            mock.patch.object(tempfile, "gettempdir", return_value=scratch),
            mock.patch.dict(os.environ, self._env("1"), clear=True),
            mock.patch("urllib.request.urlopen", side_effect=side_effect) as urlopen_mock,
            mock.patch("time.sleep") as sleep_mock,
        ):
            result = test_midiports.adafruit_dir(self)
            content = (Path(result) / "adafruit_midi" / "__init__.py").read_bytes()
        self.assertEqual(content, b"# midi ok\n")
        self.assertEqual(urlopen_mock.call_count, 3)
        self.assertEqual([call.args[0] for call in sleep_mock.call_args_list], [2, 4])

    def test_persistent_503_fails_or_skips_with_real_error_after_retries(self):
        urls = [("adafruit_midi/__init__.py", self.URL)]
        for require_network, expected_exc in (("1", AssertionError), (None, unittest.SkipTest)):
            with self.subTest(require_network=require_network):
                side_effect = [
                    _http_error(self.URL, 503, "attempt 1"),
                    _http_error(self.URL, 503, "attempt 2"),
                    _http_error(self.URL, 503, "attempt 3"),
                    _http_error(self.URL, 503, "Backend.max_conn reached"),
                ]
                with (
                    tempfile.TemporaryDirectory() as scratch,
                    mock.patch.object(test_midiports, "_fetched", None),
                    mock.patch.object(test_midiports, "_adafruit_urls", return_value=urls),
                    mock.patch.object(tempfile, "gettempdir", return_value=scratch),
                    mock.patch.dict(os.environ, self._env(require_network), clear=True),
                    mock.patch("urllib.request.urlopen", side_effect=side_effect) as urlopen_mock,
                    mock.patch("time.sleep") as sleep_mock,
                    self.assertRaises(expected_exc) as ctx,
                ):
                    test_midiports.adafruit_dir(self)
                self.assertIn("503", str(ctx.exception))
                self.assertIn("Backend.max_conn reached", str(ctx.exception))
                self.assertEqual(urlopen_mock.call_count, 4)
                self.assertEqual([call.args[0] for call in sleep_mock.call_args_list], [2, 4, 8])

    def test_404_fails_on_first_call_with_no_retry(self):
        urls = [("adafruit_midi/__init__.py", self.URL)]
        with (
            tempfile.TemporaryDirectory() as scratch,
            mock.patch.object(test_midiports, "_fetched", None),
            mock.patch.object(test_midiports, "_adafruit_urls", return_value=urls),
            mock.patch.object(tempfile, "gettempdir", return_value=scratch),
            mock.patch.dict(os.environ, self._env("1"), clear=True),
            mock.patch("urllib.request.urlopen", side_effect=_http_error(self.URL, 404, "Not Found")) as urlopen_mock,
            mock.patch("time.sleep") as sleep_mock,
            self.assertRaises(AssertionError) as ctx,
        ):
            test_midiports.adafruit_dir(self)
        self.assertIn("404", str(ctx.exception))
        self.assertEqual(urlopen_mock.call_count, 1)
        sleep_mock.assert_not_called()


class BledevHidFetchRetry(unittest.TestCase):
    def test_503_twice_then_succeeds(self):
        calls = []

        def fake_urlopen(url, timeout=30):
            calls.append(url)
            if len(calls) <= 2:
                raise _http_error(url, 503, "Backend.max_conn reached")
            return _FakeResponse(b"# hid ok\n")

        with (
            tempfile.TemporaryDirectory() as scratch,
            mock.patch.object(test_bledev_hid, "_adafruit", None),
            mock.patch.object(tempfile, "gettempdir", return_value=scratch),
            mock.patch("urllib.request.urlopen", side_effect=fake_urlopen),
            mock.patch("time.sleep") as sleep_mock,
        ):
            root = Path(test_bledev_hid.adafruit_hid_dir())
            self.assertEqual((root / "adafruit_hid" / "__init__.py").read_bytes(), b"# hid ok\n")
        self.assertEqual([call.args[0] for call in sleep_mock.call_args_list], [2, 4])

    def test_persistent_503_raises_after_retries(self):
        def fake_urlopen(url, timeout=30):
            raise _http_error(url, 503, "Backend.max_conn reached")

        with (
            tempfile.TemporaryDirectory() as scratch,
            mock.patch.object(test_bledev_hid, "_adafruit", None),
            mock.patch.object(tempfile, "gettempdir", return_value=scratch),
            mock.patch("urllib.request.urlopen", side_effect=fake_urlopen) as urlopen_mock,
            mock.patch("time.sleep") as sleep_mock,
            self.assertRaises(urllib.error.HTTPError) as ctx,
        ):
            test_bledev_hid.adafruit_hid_dir()
        self.assertEqual(ctx.exception.code, 503)
        self.assertEqual(urlopen_mock.call_count, 4)
        self.assertEqual([call.args[0] for call in sleep_mock.call_args_list], [2, 4, 8])

    def test_404_raises_on_first_call_with_no_retry(self):
        def fake_urlopen(url, timeout=30):
            raise _http_error(url, 404, "Not Found")

        with (
            tempfile.TemporaryDirectory() as scratch,
            mock.patch.object(test_bledev_hid, "_adafruit", None),
            mock.patch.object(tempfile, "gettempdir", return_value=scratch),
            mock.patch("urllib.request.urlopen", side_effect=fake_urlopen) as urlopen_mock,
            mock.patch("time.sleep") as sleep_mock,
            self.assertRaises(urllib.error.HTTPError) as ctx,
        ):
            test_bledev_hid.adafruit_hid_dir()
        self.assertEqual(ctx.exception.code, 404)
        self.assertEqual(urlopen_mock.call_count, 1)
        sleep_mock.assert_not_called()


if __name__ == "__main__":
    unittest.main()
