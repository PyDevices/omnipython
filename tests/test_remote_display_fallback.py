# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Check the automatic browser display and its failure paths."""

import builtins
import contextlib
import io
import sys
import types
import unittest
from unittest import mock

import appdev
from appdev import app
from displaydev import remotedisplay


class Display:
    def __init__(self, *args, **kwargs):
        self.args = args
        self.kwargs = kwargs
        self.server = types.SimpleNamespace(url="http://192.0.2.1/display/", name_url="http://board.local/display/")
        self.closed = False

    def fill(self, color):
        self.color = color

    def get_events(self):
        return []

    def deinit(self):
        self.closed = True


class FallbackTests(unittest.TestCase):
    def setUp(self):
        self.modules = mock.patch.dict(sys.modules)
        self.modules.start()
        sys.modules.pop("board_config", None)
        self.addCleanup(self.modules.stop)
        self.original_import = builtins.__import__
        self.missing = {"board_config", "board_peripherals", "network", "wifi", "webrepl_cfg", "wifi_manager"}
        self.available = {}
        self.importer = mock.patch("builtins.__import__", side_effect=self.import_module)
        self.importer.start()
        self.addCleanup(self.importer.stop)
        self.env = mock.patch.object(app.boarddev, "env_get", return_value="secret")
        self.env_mock = self.env.start()
        self.addCleanup(self.env.stop)
        self.remote = mock.patch.object(remotedisplay, "RemoteDisplay", Display)
        self.remote.start()
        self.addCleanup(self.remote.stop)

    def import_module(self, name, *args, **kwargs):
        if name in self.available:
            value = self.available[name]
            if isinstance(value, BaseException):
                raise value
            return value
        if name in self.missing:
            raise ModuleNotFoundError("No module named '%s'" % name, name=name)
        return self.original_import(name, *args, **kwargs)

    def test_existing_config_and_broken_imports(self):
        cfg = object()
        self.available["board_config"] = cfg
        self.assertIs(appdev.load_board_config(), cfg)
        error = ModuleNotFoundError("driver missing", name="driver")
        self.available["board_config"] = error
        with self.assertRaises(ModuleNotFoundError) as caught:
            appdev.load_board_config()
        self.assertIs(caught.exception, error)
        del self.available["board_config"]
        self.available["board_peripherals"] = error
        with self.assertRaises(ModuleNotFoundError) as caught:
            appdev.load_board_config()
        self.assertIs(caught.exception, error)

    def test_missing_module_message_without_name(self):
        self.assertTrue(app._missing_module(ImportError("no module named 'board_config'"), "board_config"))
        self.assertFalse(app._missing_module(ImportError("no module named 'driver'"), "board_config"))

    def test_desktop_without_peripherals(self):
        with mock.patch.object(app.sys, "platform", "linux"):
            with self.assertRaises(ModuleNotFoundError) as caught:
                appdev.load_board_config()
        self.assertEqual(caught.exception.name, "board_config")

    def test_password_required(self):
        self.available["board_peripherals"] = types.SimpleNamespace()
        self.env_mock.return_value = None
        with self.assertRaisesRegex(RuntimeError, "OMNIPYTHON_REMOTE_PASSWORD"):
            appdev.load_board_config()
        self.available["webrepl_cfg"] = types.SimpleNamespace(PASS="")
        with self.assertRaisesRegex(RuntimeError, "webrepl_setup"):
            appdev.load_board_config()

    def test_mcu_without_network_interface(self):
        self.available["board_peripherals"] = types.SimpleNamespace()
        with mock.patch.object(app.sys, "platform", "esp32"):
            with self.assertRaisesRegex(RuntimeError, "Wi-Fi"):
                appdev.load_board_config()

    def test_wifi_and_connect(self):
        self.available["board_peripherals"] = types.SimpleNamespace()
        wlan = types.SimpleNamespace(isconnected=lambda: False, active=lambda: False, ifconfig=lambda: ("0.0.0.0",))
        self.available["network"] = types.SimpleNamespace(STA_IF=0, AP_IF=1, WLAN=lambda _: wlan)
        connect = mock.Mock()
        self.available["wifi_manager"] = types.SimpleNamespace(connect=connect)
        with self.assertRaisesRegex(RuntimeError, "Wi-Fi"):
            appdev.load_board_config()
        connect.assert_called_once_with(setup=False)
        wlan.isconnected = lambda: True
        wlan.ifconfig = lambda: ("192.0.2.2",)
        with contextlib.redirect_stdout(io.StringIO()):
            appdev.load_board_config()

    def test_ethernet_config_skips_wifi_probes(self):
        self.available["board_peripherals"] = types.SimpleNamespace(PERIPHERALS={"ethernet"})
        wlan = mock.Mock(side_effect=RuntimeError("Wifi Unknown Error 0xffffffff"))
        lan = types.SimpleNamespace(ifconfig=lambda: ("192.0.2.2",))
        self.available["network"] = types.SimpleNamespace(STA_IF=0, AP_IF=1, WLAN=wlan, LAN=lambda: lan)
        self.available["wifi"] = AssertionError("importing wifi would open WLAN")
        self.available["wifi_manager"] = AssertionError("joining Wi-Fi would open WLAN")
        with (
            mock.patch.object(sys.implementation, "name", "micropython"),
            mock.patch.object(sys, "platform", "esp32"),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(remotedisplay._own_address(), "192.0.2.2")
            self.assertIsNone(remotedisplay._own_name())
            self.assertIn("ethernet", appdev.load_board_config().PERIPHERALS)
        wlan.assert_not_called()

    def test_lazy_roles_with_and_without_loader(self):
        for with_loader in (False, True):
            with self.subTest(with_loader=with_loader):
                button = object()
                factory = mock.Mock(return_value=button)
                keypad = types.SimpleNamespace(read=lambda: [])
                bp = types.SimpleNamespace(PERIPHERALS={"button", "audio"}, FACTORY_ROLES={"audio"}, button=factory, audio=lambda: None, keypad=lambda: keypad)
                if with_loader:
                    bp.load_peripherals = lambda ns: app.boarddev.bind_lazy(ns, bp)
                self.available["board_peripherals"] = bp
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    cfg = appdev.load_board_config()
                self.assertIs(sys.modules["board_config"], cfg)
                self.assertIs(self.original_import("board_config"), cfg)
                imported = self.original_import("board_config", fromlist=("display_drv",))
                self.assertIs(imported.display_drv, cfg.display_drv)
                self.assertEqual(cfg.display_drv.color, 0)
                self.assertEqual(cfg.host_read(), [])
                self.assertIs(cfg.keypad, keypad)
                self.assertEqual(cfg.keypad_read(), [])
                self.assertIs(cfg.button, button)
                self.assertIs(cfg.button, button)
                factory.assert_called_once_with()
                self.assertIs(cfg.audio, bp.audio)
                self.assertEqual(hasattr(cfg, "load_peripherals"), with_loader)
                self.assertEqual(output.getvalue(), "No board_config: RemoteDisplay at http://192.0.2.1/display/ (http://board.local/display/)\n")

    def test_memory_error(self):
        with mock.patch.object(remotedisplay, "alloc_buffer", side_effect=MemoryError):
            with self.assertRaisesRegex(RuntimeError, "800 bytes for 20 x 20.*OMNIPYTHON_WIDTH.*PSRAM"):
                self.remote.stop()
                remotedisplay.RemoteDisplay(20, 20)

    def test_server_memory_error_cleans_up_route(self):
        self.remote.stop()
        route = mock.Mock(path="/display")
        web = types.SimpleNamespace(add=lambda *args: route)
        with mock.patch.object(remotedisplay.httpserver, "start", return_value=web), \
             mock.patch.object(remotedisplay.httpserver, "server", return_value=types.SimpleNamespace(port=80)), \
             mock.patch.object(remotedisplay, "_own_address", return_value="192.0.2.1"), \
             mock.patch.object(remotedisplay, "_own_name", return_value=None), \
             mock.patch.object(remotedisplay, "_board_name", return_value=None), \
             mock.patch.object(remotedisplay, "every", side_effect=MemoryError):
            with self.assertRaisesRegex(RuntimeError, "800 bytes for 20 x 20"):
                remotedisplay.RemoteDisplay(20, 20)
        route.remove.assert_called_once_with()

    def test_status_light_and_cleanup_on_failed_setup(self):
        light = object()
        bp = types.SimpleNamespace(PERIPHERALS=set(), STATUS_LIGHT=light)
        self.available["board_peripherals"] = bp
        with mock.patch.object(app.boarddev, "status_light") as status:
            with contextlib.redirect_stdout(io.StringIO()):
                appdev.load_board_config()
        status.assert_called_once_with(light)
        sys.modules.pop("board_config", None)
        display = Display()
        bp.keypad = mock.Mock(side_effect=ValueError("keypad failed"))
        with mock.patch.object(remotedisplay, "RemoteDisplay", return_value=display):
            with self.assertRaisesRegex(ValueError, "keypad failed"):
                appdev.load_board_config()
        self.assertTrue(display.closed)
        self.assertNotIn("board_config", sys.modules)

    def test_circuitpython_wifi_and_webrepl_password(self):
        self.available["board_peripherals"] = types.SimpleNamespace()
        self.available["wifi"] = types.SimpleNamespace(radio=types.SimpleNamespace(ipv4_address="192.0.2.1"))
        self.available["webrepl_cfg"] = types.SimpleNamespace(PASS="websecret")
        self.env_mock.return_value = None
        with contextlib.redirect_stdout(io.StringIO()):
            cfg = appdev.load_board_config()
        self.assertEqual(cfg.display_drv.kwargs["password"], "websecret")

    def test_lvgl_start_calls_loader(self):
        import ast
        from pathlib import Path
        source = (Path(__file__).parents[1] / "lib/appdev/lvgl.py").read_text()
        tree = ast.parse(source)
        node = next(item for item in tree.body if isinstance(item, ast.FunctionDef) and item.name == "start")
        namespace = {"app": None, "display_drv": None, "_LV_NESTING": None, "main": mock.Mock()}
        cfg = object()
        instance = types.SimpleNamespace(primary=object(), quit_requested=False)
        constructor = mock.Mock(return_value=instance)
        constructor.current = mock.Mock(return_value=None)
        loader = mock.Mock(return_value=cfg)
        namespace["appdev"] = types.SimpleNamespace(App=constructor, load_board_config=loader)
        exec(compile(ast.Module(body=[node], type_ignores=[]), "lvgl.py", "exec"), namespace)
        self.assertIs(namespace["start"](), instance)
        loader.assert_called_once_with()
        constructor.assert_called_once_with(cfg)


if __name__ == "__main__":
    unittest.main()
