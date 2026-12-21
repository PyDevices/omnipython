# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""``lib/wifi.py`` against a fake ``network.WLAN`` on a fake clock.

Covers a static address (``ifconfig()`` set before ``connect()``) and the
deprecated ``connect_from_secrets()``. How
``wifi_manager`` treats a static address and a link is in
``test_wifi_manager.py``.
"""

import importlib
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import _env  # noqa: F401
from fake_wlan import FakeWLAN, clock as _clock, sleep_ms as _sleep_ms, ticks_diff as _ticks_diff, ticks_ms as _ticks_ms

def _load(wlan):
    net = types.ModuleType("network")
    net.STA_IF = FakeWLAN.STA_IF
    net.WLAN = lambda _if: wlan
    fake_time = types.ModuleType("time")
    fake_time.sleep_ms = _sleep_ms
    fake_time.ticks_ms = _ticks_ms
    fake_time.ticks_diff = _ticks_diff
    real_time = sys.modules["time"]
    sys.modules["network"] = net
    sys.modules["time"] = fake_time
    try:
        sys.modules.pop("wifi", None)
        wifi = importlib.import_module("wifi")
    finally:
        sys.modules["time"] = real_time
    return wifi


class ConnectFromSecretsTests(unittest.TestCase):
    """``connect_from_secrets()`` is the old boot.py call, now a deprecated
    call into ``wifi_manager.connect()``."""

    def setUp(self):
        _clock[0] = 0

    def tearDown(self):
        for name in ("wifi", "network", "wifi_manager"):
            sys.modules.pop(name, None)

    def _manager(self):
        sys.modules.pop("wifi_manager", None)
        return importlib.import_module("wifi_manager")

    def test_an_old_boot_py_line_joins_from_secrets_py(self):
        wifi = _load(FakeWLAN())
        manager = self._manager()
        radio = mock.Mock()
        radio.ip.return_value = None
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(sys.modules):
            Path(tmp, "secrets.py").write_text("WIFI_SSID = 'sample'\nWIFI_PASSWORD = 'fake-pass'\n")
            sys.modules.pop("secrets", None)
            with (
                mock.patch.object(sys, "path", [tmp] + sys.path),
                mock.patch.object(manager.boarddev, "_drive", lambda platform=None: tmp),
                mock.patch.object(manager.boarddev, "_env_raw", lambda name: None),
                mock.patch.object(manager, "_radio", return_value=radio),
                mock.patch.object(manager, "_load", return_value=[]),
                mock.patch.object(manager, "_apply_power_save"),
            ):
                self.assertFalse(wifi.connect_from_secrets(wait=False))
        radio.start.assert_called_once_with("sample", "fake-pass")

    def test_the_old_arguments_pass_through(self):
        wifi = _load(FakeWLAN())
        manager = self._manager()
        with mock.patch.object(manager, "connect", return_value="10.0.0.5") as connect:
            self.assertTrue(wifi.connect_from_secrets("secrets", wait=False, ntp=False, timeout=9))
        connect.assert_called_once_with(setup=False, wait=False, ntp=False, timeout=9)

    def test_another_module_is_refused_with_a_clear_message(self):
        wifi = _load(FakeWLAN())
        with self.assertRaises(ValueError) as caught:
            wifi.connect_from_secrets("mine")
        self.assertIn("settings.toml", str(caught.exception))


class StaticAddressTests(unittest.TestCase):
    """A board with a fixed address on one network can take one from DHCP
    on another, and go back to its own afterwards."""

    def setUp(self):
        _clock[0] = 0

    def tearDown(self):
        for name in ("wifi", "network"):
            sys.modules.pop(name, None)

    def test_a_fixed_address_reads_back(self):
        wlan = FakeWLAN()
        wlan.ifconfig(("10.0.0.42", "255.255.255.0", "10.0.0.1", "10.0.0.1"))
        wifi = _load(wlan)
        self.assertEqual(wifi.radio.ipv4_static, ("10.0.0.42", "255.255.255.0", "10.0.0.1", "10.0.0.1"))

    def test_a_dhcp_board_has_no_fixed_address(self):
        wlan = FakeWLAN(ip="10.0.0.77", linked=True)
        wifi = _load(wlan)
        self.assertIsNone(wifi.radio.ipv4_static)

    def test_start_dhcp_takes_an_address_from_the_new_network(self):
        wlan = FakeWLAN()
        wlan.ifconfig(("10.0.0.42", "255.255.255.0", "10.0.0.1", "10.0.0.1"))
        wifi = _load(wlan)
        wifi.radio.start_dhcp()
        self.assertIsNone(wifi.radio.ipv4_static)
        wifi.radio.connect("garage", "pw")
        self.assertEqual(wifi.radio.ipv4_address, "10.0.0.77")
        # and it is safe to ask twice
        wifi.radio.start_dhcp()

    def test_a_port_without_ipconfig_uses_ifconfig(self):
        wlan = FakeWLAN()
        wlan.ifconfig(("10.0.0.42", "255.255.255.0", "10.0.0.1", "10.0.0.1"))
        ipconfig = FakeWLAN.ipconfig
        del FakeWLAN.ipconfig
        try:
            wifi = _load(wlan)
            self.assertIsNone(wifi.radio.ipv4_static)  # it can't tell
            wifi.radio.start_dhcp()
            self.assertTrue(wlan.dhcp)
        finally:
            FakeWLAN.ipconfig = ipconfig


class CircuitPythonTests(unittest.TestCase):
    """On CircuitPython the shim never stands in for the native ``wifi``."""

    def tearDown(self):
        sys.modules.pop("wifi", None)

    def test_a_build_without_a_radio_gets_an_import_error_naming_it(self):
        name = sys.implementation.name
        sys.modules.pop("wifi", None)
        # A CircuitPython time module has no sleep_ms, as on the device.
        real_time = sys.modules["time"]
        cp_time = types.ModuleType("time")
        sys.modules["time"] = cp_time
        sys.implementation.name = "circuitpython"
        try:
            with self.assertRaises(ImportError) as ctx:
                importlib.import_module("wifi")
        finally:
            sys.implementation.name = name
            sys.modules["time"] = real_time
        self.assertIn("radio", str(ctx.exception))
        self.assertNotIn("sleep_ms", str(ctx.exception))


class SyncTimeLogTests(unittest.TestCase):
    """``wifi.sync_time()`` uses ``boarddev.log`` when available, and still
    works standalone when ``wifi.py`` is the only file on a board."""

    def setUp(self):
        _clock[0] = 0

    def tearDown(self):
        for name in ("wifi", "network", "ntptime"):
            sys.modules.pop(name, None)

    def test_sync_time_routes_through_boarddev_log_and_prints_by_default(self):
        import boarddev
        import contextlib
        import io

        wifi = _load(FakeWLAN())
        ntp = types.ModuleType("ntptime")
        ntp.settime = lambda: None
        sys.modules["ntptime"] = ntp

        prev = boarddev.set_log(None)
        try:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertTrue(wifi.sync_time())
            self.assertEqual(buf.getvalue().strip(), "wifi: ntp ok")

            err = OSError("timeout")

            def fail():
                raise err

            ntp.settime = fail
            entries = []
            boarddev.set_log(lambda source, message, exc: entries.append((source, message, exc)))
            self.assertFalse(wifi.sync_time())
            self.assertEqual(entries, [("wifi", "ntp failed.", err)])
        finally:
            boarddev.set_log(prev)

    def test_wifi_imports_and_logs_without_boarddev(self):
        import contextlib
        import io

        ntp = types.ModuleType("ntptime")
        ntp.settime = lambda: None
        sys.modules["ntptime"] = ntp
        with mock.patch.dict(sys.modules, {"boarddev": None}):
            wifi = _load(FakeWLAN())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertTrue(wifi.sync_time())
            self.assertEqual(buf.getvalue().strip(), "wifi: ntp ok")


if __name__ == "__main__":
    unittest.main()
