# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""The ESP32-P4-WIFI6 LT8912B HDMI config: when it shows the screen in a browser."""

import contextlib
import io
from pathlib import Path
import re
import sys
import types
import unittest
from unittest import mock

_TESTS = Path(__file__).resolve().parent
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))
import _env  # noqa: E402  (lib/ and drivers/ on the path)

if str(_env.ROOT / "drivers" / "display") not in sys.path:
    sys.path.insert(0, str(_env.ROOT / "drivers" / "display"))

import appdev  # noqa: E402
import lt8912b  # noqa: E402

CONFIG = _env.ROOT / "board_configs" / "fbdisplay" / "esp32-p4-wifi6_lt8912b-hdmi" / "board_config.py"


class HdmiConfigBrowserTests(unittest.TestCase):
    def setUp(self):
        self.mirrored = []
        test = self

        class FakeBridge:
            def __init__(self, bus, i2c, **kwargs):
                self.hot_plug_detected = test.monitor

        def mirror(display, password=None):
            test.mirrored.append((display, password))
            return types.SimpleNamespace(read=lambda: [])

        bridge = types.ModuleType("lt8912b")
        for name in ("MODES", "best_mode", "check", "fit", "parse_edid", "read_edid"):
            setattr(bridge, name, getattr(lt8912b, name))
        bridge.LT8912B = FakeBridge
        remote = types.ModuleType("displaydev.remotedisplay")
        remote.mirror = mirror
        fbdisplay = types.ModuleType("displaydev.fbdisplay")
        fbdisplay.FBDisplay = lambda fb: types.SimpleNamespace(fb=fb)
        peripherals = types.ModuleType("board_peripherals")
        peripherals.PERIPHERALS = frozenset()
        peripherals.i2c = lambda freq: "i2c"
        peripherals.load_peripherals = lambda ns: None
        self.modules = {
            "machine": types.SimpleNamespace(Pin=lambda n: n),
            "mipidsi": types.SimpleNamespace(Bus=lambda **kwargs: "bus"),
            "lt8912b": bridge,
            "displaydev.fbdisplay": fbdisplay,
            "displaydev.remotedisplay": remote,
            "board_peripherals": peripherals,
        }
        self.monitor = True

    def _load(self, browser, monitor, webrepl_pass="secret"):
        self.monitor = monitor
        source = CONFIG.read_text()
        source, n = re.subn(r'^BROWSER = .*$', "BROWSER = %r" % (browser,), source, flags=re.M)
        self.assertEqual(n, 1, "the config sets BROWSER once")
        modules = dict(self.modules)
        modules["webrepl_cfg"] = None if webrepl_pass is None else types.SimpleNamespace(PASS=webrepl_pass)
        config = types.ModuleType("board_config")
        config.__file__ = str(CONFIG)
        out = io.StringIO()
        with mock.patch.dict(sys.modules, modules), contextlib.redirect_stdout(out):
            exec(compile(source, str(CONFIG), "exec"), config.__dict__)
        return config, out.getvalue()

    def test_devkit_import_saves_an_explicit_usb_route_once(self):
        devkit = CONFIG.parent.with_name("esp32-p4-wifi6-dev-kit_lt8912b-hdmi")
        peripherals = self.modules["board_peripherals"]
        peripherals.USB_DEVICE_MODE = "full-phy0"
        peripherals.load_peripherals = mock.Mock()
        self.modules["machine"].I2C = mock.Mock()
        nvs = mock.Mock()
        nvs.get_i32.side_effect = OSError()
        self.modules["esp32"] = types.SimpleNamespace(NVS=mock.Mock(return_value=nvs))

        with (
            mock.patch.dict(sys.modules, self.modules),
            mock.patch.object(sys, "path", [str(devkit), *sys.path]),
            mock.patch.object(sys.implementation, "name", "micropython"),
            mock.patch.object(sys, "platform", "esp32"),
        ):
            sys.modules.pop("board_config", None)
            config = appdev.load_board_config()

        self.assertEqual(Path(config.__file__), devkit / "board_config.py")
        nvs.set_i32.assert_called_once_with("usb_mode", 2)
        nvs.commit.assert_called_once_with()
        peripherals.load_peripherals.assert_not_called()

    def test_default_is_unplugged(self):
        self.assertIn('\nBROWSER = "unplugged"\n', CONFIG.read_text())

    def test_no_monitor_shows_the_browser(self):
        config, _ = self._load("unplugged", monitor=False)
        self.assertEqual(self.mirrored, [(config.display_drv, "secret")])
        self.assertEqual(config.host_read(), [])

    def test_monitor_leaves_it_off(self):
        config, _ = self._load("unplugged", monitor=True)
        self.assertEqual(self.mirrored, [])
        self.assertFalse(hasattr(config, "host_read"))

    def test_always_shows_it_with_a_monitor(self):
        config, _ = self._load("always", monitor=True)
        self.assertEqual(self.mirrored, [(config.display_drv, "secret")])

    def test_none_never_shows_it(self):
        config, _ = self._load(None, monitor=False)
        self.assertEqual(self.mirrored, [])
        self.assertFalse(hasattr(config, "host_read"))

    def test_no_password_stays_off_and_says_so(self):
        config, out = self._load("unplugged", monitor=False, webrepl_pass=None)
        self.assertEqual(self.mirrored, [])
        self.assertFalse(hasattr(config, "host_read"))
        self.assertIn("webrepl_cfg.py", out)

    def test_unknown_choice_is_refused(self):
        for monitor in (True, False):
            with self.assertRaises(ValueError):
                self._load("sometimes", monitor=monitor)


if __name__ == "__main__":
    unittest.main()
