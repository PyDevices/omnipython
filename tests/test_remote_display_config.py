# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""The remote-display board config: a RemoteDisplay beside any board's peripherals."""

import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest import mock

_TESTS = Path(__file__).resolve().parent
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))
import _env  # noqa: E402, F401  (lib/ and drivers/ on the path)

import boarddev  # noqa: E402

ROOT = _env.ROOT
CONFIG = ROOT / "board_configs" / "nodisplay" / "remote-display" / "board_config.py"
NODISPLAY = ROOT / "board_configs" / "nodisplay"
if str(ROOT / "drivers" / "input") not in sys.path:
    sys.path.insert(0, str(ROOT / "drivers" / "input"))  # keypad_gpio


class _Pin:
    def __init__(self, level=1):
        self.level = level

    def value(self):
        return self.level


def _peripherals(with_keypad):
    mod = types.ModuleType("board_peripherals")
    mod.PERIPHERALS = frozenset({"thing"})
    mod.thing = lambda: "made"
    mod.pin = _Pin()

    def load_peripherals(ns):
        boarddev.bind_lazy(ns, mod)

    mod.load_peripherals = load_peripherals
    if with_keypad:

        def keypad():
            from omnipython import keys
            from keypad_gpio import GPIOButtons

            return GPIOButtons({"a": (mod.pin, keys.K_RETURN)})

        mod.keypad = keypad
    return mod


_ON_PATH = object()  # _load imports board_peripherals from sys.path


class _FakePin:
    IN = OUT = PULL_UP = 0

    def __init__(self, id, mode=None, pull=None, value=None):
        self.id = id
        self.level = 1

    def value(self):
        return self.level


class _FakeI2C:
    def __init__(self, *args, **kwargs):
        self.args, self.kwargs = args, kwargs


class _FakeMachine(types.ModuleType):
    """A machine module that keeps one pin object per GPIO, so a test can press a button."""

    def __init__(self):
        super().__init__("machine")
        self.pins = {}
        self.I2C = _FakeI2C
        machine = self

        class Pin(_FakePin):
            def __new__(cls, id, *args, **kwargs):
                if id not in machine.pins:
                    machine.pins[id] = _FakePin(id)
                return machine.pins[id]

            def __init__(self, *args, **kwargs):
                pass

        self.Pin = Pin


class RemoteDisplayConfigTests(unittest.TestCase):
    def setUp(self):
        self.made = []
        test = self

        class FakeRemoteDisplay:
            def __init__(self, width, height, port=80, *, password=None):
                self.width, self.height, self.port, self.password = width, height, port, password
                test.made.append(self)

            def get_events(self):
                return []

            def fill(self, color):
                pass

        remote = types.ModuleType("displaydev.remotedisplay")
        remote.RemoteDisplay = FakeRemoteDisplay
        self.modules = {"displaydev.remotedisplay": remote}
        # env_set writes os.environ too: give each test its own copy.
        names = ("OMNIPYTHON_REMOTE_PASSWORD", "OMNIPYTHON_WIDTH", "OMNIPYTHON_HEIGHT", "OMNIPYTHON_REMOTE_PORT")
        environ = mock.patch.dict(os.environ)
        environ.start()
        self.addCleanup(environ.stop)
        for name in names:
            os.environ.pop(name, None)
            boarddev._overrides.pop(name, None)
            self.addCleanup(boarddev._overrides.pop, name, None)

    def _load(self, peripherals, webrepl_pass=None):
        modules = dict(self.modules)
        modules["board_peripherals"] = peripherals
        if peripherals is _ON_PATH:
            modules.pop("board_peripherals")  # imported from sys.path
            sys.modules.pop("board_peripherals", None)
        if webrepl_pass is None:
            modules["webrepl_cfg"] = None  # an import of it raises ImportError
        else:
            modules["webrepl_cfg"] = types.SimpleNamespace(PASS=webrepl_pass)
        with mock.patch.dict(sys.modules, modules):
            spec = importlib.util.spec_from_file_location("board_config", CONFIG)
            config = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(config)
        return config

    def test_defaults_and_webrepl_password(self):
        config = self._load(_peripherals(False), webrepl_pass="secret")
        display = config.display_drv
        self.assertEqual((display.width, display.height, display.port), (480, 320, 80))
        self.assertEqual(display.password, "secret")
        self.assertEqual(config.host_read(), [])
        self.assertFalse(hasattr(config, "keypad"))

    def test_board_peripherals_bind(self):
        config = self._load(_peripherals(False), webrepl_pass="secret")
        self.assertEqual(config.PERIPHERALS, frozenset({"thing"}))
        self.assertEqual(config.thing, "made")

    def test_environment_overrides(self):
        boarddev.env_set("OMNIPYTHON_REMOTE_PASSWORD", "other")
        boarddev.env_set("OMNIPYTHON_WIDTH", 320)
        boarddev.env_set("OMNIPYTHON_HEIGHT", 240)
        boarddev.env_set("OMNIPYTHON_REMOTE_PORT", 8080)
        display = self._load(_peripherals(False)).display_drv
        self.assertEqual((display.width, display.height, display.port), (320, 240, 8080))
        self.assertEqual(display.password, "other")

    def test_no_password_refuses(self):
        with self.assertRaises(ImportError) as caught:
            self._load(_peripherals(False))
        self.assertIn("OMNIPYTHON_REMOTE_PASSWORD", str(caught.exception))
        self.assertEqual(self.made, [])

    def test_board_buttons_become_keypad(self):
        from omnipython import keys

        peripherals = _peripherals(True)
        config = self._load(peripherals, webrepl_pass="secret")
        self.assertEqual(config.keypad_read(), [])
        peripherals.pin.level = 0
        self.assertEqual(config.keypad_read(), [keys.K_RETURN])

    def test_missing_board_peripherals_says_what_to_install(self):
        with self.assertRaises(ImportError) as caught:
            self._load(None, webrepl_pass="secret")
        self.assertIn("install your board's own package", str(caught.exception))
        self.assertEqual(self.made, [])

    def test_error_inside_board_peripherals_rises_as_it_is(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "board_peripherals.py").write_text("import no_such_driver\n")
            with mock.patch.object(sys, "path", [folder] + sys.path):
                with self.assertRaises(ImportError) as caught:
                    self._load(_ON_PATH, webrepl_pass="secret")
        self.assertIn("no_such_driver", str(caught.exception))

    def test_bare_qtpy_esp32_pico_runs_remote_display(self):
        from omnipython import keys

        machine = _FakeMachine()
        with mock.patch.dict(sys.modules, {"machine": machine}):
            spec = importlib.util.spec_from_file_location(
                "board_peripherals", NODISPLAY / "qtpy_esp32_pico" / "board_peripherals.py"
            )
            peripherals = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(peripherals)
            config = self._load(peripherals, webrepl_pass="secret")
            self.assertEqual(config.PERIPHERALS, frozenset({"pixels", "boot_button", "i2c", "wlan", "ble"}))
            self.assertEqual(config.keypad_read(), [])
            machine.pins[0].level = 0  # Boot held down
            self.assertEqual(config.keypad_read(), [keys.K_RETURN])
            self.assertEqual(peripherals.i2c().args, (1,))
            self.assertEqual((peripherals.i2c().kwargs["sda"].id, peripherals.i2c().kwargs["scl"].id), (22, 19))

    def test_every_headless_board_has_peripherals_only(self):
        # A headless board's package must not bring a board_config.py: that
        # would overwrite this one, or a display's, when both are installed.
        for folder in sorted(NODISPLAY.iterdir()):
            if folder.name == "remote-display" or not (folder / "manifest.py").is_file():
                continue
            with self.subTest(board=folder.name):
                self.assertTrue((folder / "board_peripherals.py").is_file())
                self.assertFalse((folder / "board_config.py").exists())


if __name__ == "__main__":
    unittest.main()
