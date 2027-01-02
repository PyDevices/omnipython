# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Smoke / contract tests for desktop board_config (MCU-shaped, AutoDisplay)."""

import os
from pathlib import Path
import sys
import types
import unittest
from unittest import mock

_TESTS = Path(__file__).resolve().parent
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))
import _env  # noqa: E402, F401 — lib/ + drivers/ (audiodev, _sdl2, …)

ROOT = _env.ROOT
DESKTOP = ROOT / "board_configs" / "desktop"

for path in (str(DESKTOP),):
    if path not in sys.path:
        sys.path.insert(0, path)


def _purge_board_modules():
    # boarddev stays: other test modules hold it and set its overrides, and a
    # fresh copy here would leave their overrides unread by everything else.
    for name in list(sys.modules):
        if (
            name in ("board_config", "board_peripherals")
            or name.startswith("board_config.")
            or name.startswith("board_peripherals.")
        ):
            sys.modules.pop(name, None)


class DesktopBoardConfigContractTests(unittest.TestCase):
    def setUp(self):
        _purge_board_modules()

    def tearDown(self):
        _purge_board_modules()

    def test_eager_mcu_shape_with_mocked_autodisplay(self):
        display = mock.Mock(name="display_drv")
        display.needs_refresh = True
        display.fill = mock.Mock()
        display.get_events = mock.Mock(name="get_events")
        displaydev_mod = types.ModuleType("displaydev")
        displaydev_auto = types.ModuleType("displaydev.auto")
        displaydev_auto.AutoDisplay = mock.Mock(return_value=display)
        displaydev_mod.auto = displaydev_auto

        with mock.patch.dict(
            sys.modules,
            {
                "displaydev": displaydev_mod,
                "displaydev.auto": displaydev_auto,
            },
        ):
            import board_config

        self.assertIs(board_config.display_drv, display)
        self.assertIs(board_config.host_read, display.get_events)
        self.assertFalse(hasattr(board_config, "app"))
        # CPython has the computer's cameras too (hostcamera.PanelCamera).
        self.assertEqual(board_config.PERIPHERALS, frozenset({"audio_out", "pcm_out", "pcm_in", "camera"}))
        import board_peripherals

        self.assertTrue(callable(board_peripherals.audio_out))
        self.assertTrue(callable(board_peripherals.pcm_out))
        self.assertTrue(callable(board_peripherals.pcm_in))
        # There is no audio_in: capture has no sample-player layer, so a name
        # implying one would be the same vagueness that let audio_out mean
        # two different return types.
        self.assertFalse(hasattr(board_peripherals, "audio_in"))
        self.assertNotIn("width", board_config.__dict__)
        self.assertNotIn("height", board_config.__dict__)
        display.fill.assert_called_once_with(0)

    def _load_with_env(self, env):
        display = mock.Mock(name="display_drv")
        displaydev_mod = types.ModuleType("displaydev")
        displaydev_auto = types.ModuleType("displaydev.auto")
        displaydev_auto.AutoDisplay = mock.Mock(return_value=display)
        displaydev_mod.auto = displaydev_auto
        with mock.patch.dict(os.environ, env), mock.patch.dict(
            sys.modules, {"displaydev": displaydev_mod, "displaydev.auto": displaydev_auto}
        ):
            import board_config  # noqa: F401
        return displaydev_auto.AutoDisplay.call_args.kwargs

    def test_omnipython_maximized_opens_maximised(self):
        self.assertTrue(self._load_with_env({"OMNIPYTHON_MAXIMIZED": "1"})["maximized"])

    def _size(self, platform, env=None):
        clean = {k: v for k, v in os.environ.items() if k not in ("OMNIPYTHON_WIDTH", "OMNIPYTHON_HEIGHT")}
        with mock.patch.dict(os.environ, clean, clear=True), mock.patch.object(sys, "platform", platform):
            kwargs = self._load_with_env(env or {})
        _purge_board_modules()
        return kwargs["width"], kwargs["height"]

    def test_desktop_default_is_800_by_480(self):
        for platform in ("linux", "win32", "darwin"):
            self.assertEqual(self._size(platform), (800, 480), platform)

    def test_browser_default_is_320_by_480(self):
        # MicroPython's webassembly port says "webassembly", Pyodide "emscripten".
        for platform in ("webassembly", "emscripten"):
            self.assertEqual(self._size(platform), (320, 480), platform)

    def test_browser_round_setting_is_optional_and_explicit(self):
        for setting, expected in (("1", True), ("0", False), (None, None)):
            with self.subTest(setting=setting):
                _purge_board_modules()
                env = {} if setting is None else {"OMNIPYTHON_ROUND": setting}
                display = mock.Mock(name="display_drv")
                with (
                    mock.patch("displaydev.auto.AutoDisplay", return_value=display),
                    mock.patch.dict(os.environ, env, clear=True),
                    mock.patch.object(sys, "platform", "webassembly"),
                ):
                    import board_config  # noqa: F401
                self.assertIs(vars(display).get("round"), expected)

    def test_environment_overrides_the_default(self):
        env = {"OMNIPYTHON_WIDTH": "1024", "OMNIPYTHON_HEIGHT": "600"}
        self.assertEqual(self._size("linux", env), (1024, 600))
        self.assertEqual(self._size("emscripten", env), (1024, 600))

    def _window(self, platform, env, notebook=False):
        clean = {
            k: v
            for k, v in os.environ.items()
            if k
            not in (
                "OMNIPYTHON_WIDTH",
                "OMNIPYTHON_HEIGHT",
                "OMNIPYTHON_MAXIMIZED",
                "OMNIPYTHON_SCALE",
                "SDL_VIDEODRIVER",
            )
        }
        import builtins

        patches = {"get_ipython": lambda: None} if notebook else {}
        with mock.patch.dict(os.environ, clean, clear=True), mock.patch.object(
            sys, "platform", platform
        ), mock.patch.dict(builtins.__dict__, patches):
            kwargs = self._load_with_env(env)
        _purge_board_modules()
        return kwargs

    def _maximized(self, platform, env, notebook=False):
        return self._window(platform, env, notebook)["maximized"]

    def test_maximised_with_no_scale_lets_the_window_pick(self):
        for platform in ("win32", "linux", "android"):
            self.assertIsNone(self._window(platform, {})["scale"], platform)

    def test_a_scale_given_always_wins(self):
        for env in ({"OMNIPYTHON_SCALE": "2"}, {"OMNIPYTHON_SCALE": "2", "OMNIPYTHON_MAXIMIZED": "0"}):
            self.assertEqual(self._window("linux", env)["scale"], 2.0, env)

    def test_a_fixed_window_opens_at_2(self):
        for env in ({"OMNIPYTHON_MAXIMIZED": "0"}, {"OMNIPYTHON_WIDTH": "1280"}):
            self.assertEqual(self._window("win32", env)["scale"], 2.0, env)
        self.assertEqual(self._window("emscripten", {})["scale"], 2.0)

    def test_windows_linux_and_android_open_maximised_by_default(self):
        for platform in ("win32", "linux", "android"):
            self.assertTrue(self._maximized(platform, {}), platform)

    def test_a_size_or_maximized_0_keeps_a_fixed_window(self):
        for platform in ("win32", "linux", "android"):
            for env in (
                {"OMNIPYTHON_WIDTH": "1280", "OMNIPYTHON_HEIGHT": "720"},
                {"OMNIPYTHON_WIDTH": "1280"},
                {"OMNIPYTHON_HEIGHT": "720"},
                {"OMNIPYTHON_MAXIMIZED": "0"},
            ):
                self.assertFalse(self._maximized(platform, env), (platform, env))

    def test_maximized_1_wins_over_a_size(self):
        env = {"OMNIPYTHON_WIDTH": "1280", "OMNIPYTHON_HEIGHT": "720", "OMNIPYTHON_MAXIMIZED": "1"}
        self.assertTrue(self._maximized("linux", env))

    def test_browser_notebook_and_macos_keep_a_fixed_size(self):
        # MicroPython's webassembly port says "webassembly", Pyodide "emscripten".
        for platform in ("webassembly", "emscripten", "darwin"):
            self.assertFalse(self._maximized(platform, {}), platform)
        self.assertFalse(self._maximized("linux", {}, notebook=True))
        self.assertFalse(self._maximized("win32", {}, notebook=True))

    def test_a_headless_sdl_run_keeps_a_fixed_size(self):
        for driver in ("dummy", "offscreen"):
            self.assertFalse(self._maximized("linux", {"SDL_VIDEODRIVER": driver}), driver)


class DesktopBoardConfigHeadlessSmoke(unittest.TestCase):
    def setUp(self):
        _purge_board_modules()
        os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
        os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

    def tearDown(self):
        _purge_board_modules()

    def test_import_constructs_display_and_exports_inputs(self):
        import board_config

        self.assertTrue(hasattr(board_config, "display_drv"))
        self.assertFalse(hasattr(board_config, "app"))
        self.assertIn("audio_out", board_config.PERIPHERALS)
        self.assertIn("pcm_in", board_config.PERIPHERALS)
        self.assertTrue(hasattr(board_config.display_drv, "width"))
        self.assertTrue(hasattr(board_config.display_drv, "height"))
        self.assertTrue(callable(board_config.display_drv.get_events))
        self.assertFalse(hasattr(board_config, "width"))
        name = type(board_config.display_drv).__name__
        self.assertIn(name, ("PGDisplay", "SDLDisplay", "PSDisplay", "JNDisplay"))
        self.assertEqual(board_config.host_read, board_config.display_drv.get_events)

    def test_application_can_opt_into_appdev(self):
        import board_config
        import appdev

        app = appdev.App(board_config, refresh_period=0)
        self.addCleanup(app.stop_timer)
        self.assertIs(app.primary, board_config.display_drv)
        self.assertEqual(app.host_dev._read, board_config.display_drv.get_events)


if __name__ == "__main__":
    unittest.main()
