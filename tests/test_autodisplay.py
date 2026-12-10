# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Unit tests for ``displaydev.auto`` host selection."""

import builtins
import os
import sys
import types
import unittest
from unittest import mock

import _env  # noqa: F401

from displaydev import auto as ad
from displaydev.auto import AutoDisplay, host_kind


class TestHostKind(unittest.TestCase):
    def test_pyscript(self):
        fake = types.ModuleType("pyscript")
        with mock.patch.dict(sys.modules, {"pyscript": fake}):
            self.assertEqual(host_kind(), "pyscript")

    def test_pyodide_without_pyscript(self):
        with mock.patch.dict(sys.modules, {"pyscript": None}), mock.patch.object(
            builtins, "get_ipython", create=True, side_effect=NameError
        ), mock.patch.object(ad.sys, "platform", "emscripten"):
            self.assertEqual(host_kind(), "pyscript")

    def test_jupyter(self):
        with mock.patch.dict(sys.modules, {"pyscript": None}), mock.patch.object(
            builtins, "get_ipython", create=True, return_value=object()
        ):
            self.assertEqual(host_kind(), "jupyter")

    def test_desktop(self):
        with mock.patch.dict(sys.modules, {"pyscript": None}), mock.patch.object(
            builtins, "get_ipython", create=True, side_effect=NameError
        ), mock.patch.object(ad.sys, "platform", "linux"):
            self.assertEqual(host_kind(), "desktop")

    def test_android(self):
        with mock.patch.object(ad.sys, "platform", "android"):
            self.assertEqual(host_kind(), "android")


class TestAutoDisplay(unittest.TestCase):
    def test_pyscript_returns_display(self):
        display = mock.Mock(name="PSDisplay")
        display.get_events = mock.Mock(name="ps_get_events")
        ps_mod = types.ModuleType("displaydev.pyscriptdisplay")
        ps_mod.PSDisplay = mock.Mock(return_value=display)
        with mock.patch.object(ad, "host_kind", return_value="pyscript"), mock.patch.dict(
            sys.modules, {"displaydev.pyscriptdisplay": ps_mod}
        ):
            result = AutoDisplay(width=100, height=200, canvas_id="c1", quiet=True)
        self.assertIs(result, display)
        self.assertIs(result.get_events, display.get_events)
        ps_mod.PSDisplay.assert_called_once_with("c1", 100, 200, quiet=True)

    def test_jupyter_returns_display(self):
        display = mock.Mock(name="JNDisplay")
        display.get_events = mock.Mock(name="jn_get_events")
        jn_mod = types.ModuleType("displaydev.jupyterdisplay")
        jn_mod.JNDisplay = mock.Mock(return_value=display)
        with mock.patch.object(ad, "host_kind", return_value="jupyter"), mock.patch.dict(
            sys.modules, {"displaydev.jupyterdisplay": jn_mod}
        ):
            result = AutoDisplay(width=80, height=60, quiet=True)
        self.assertIs(result, display)
        jn_mod.JNDisplay.assert_called_once_with(80, 60, quiet=True)

    def test_desktop_pg_first(self):
        display = mock.Mock(name="PGDisplay")
        display.get_events = mock.Mock(name="pg_get_events")
        pg_mod = types.ModuleType("displaydev.pygamedisplay")
        pg_mod.PGDisplay = mock.Mock(return_value=display)
        with mock.patch.object(ad, "host_kind", return_value="desktop"), mock.patch.object(
            ad.sys, "platform", "linux"
        ), mock.patch.dict(sys.modules, {"displaydev.pygamedisplay": pg_mod}):
            result = AutoDisplay(
                width=320,
                height=480,
                rotation=90,
                scale=2.0,
                title="t",
                quiet=True,
            )
        self.assertIs(result, display)
        self.assertIs(result.get_events, display.get_events)
        pg_mod.PGDisplay.assert_called_once_with(
            width=320,
            height=480,
            rotation=90,
            title="t",
            scale=2.0,
            quiet=True,
            maximized=False,
        )

    def test_desktop_falls_back_to_sdl(self):
        display = mock.Mock(name="SDLDisplay")
        display.get_events = mock.Mock(name="sdl_get_events")
        sdl_mod = types.ModuleType("displaydev.sdldisplay")
        sdl_mod.SDLDisplay = mock.Mock(return_value=display)
        with mock.patch.object(ad, "host_kind", return_value="desktop"), mock.patch.object(
            ad.sys, "platform", "linux"
        ), mock.patch.dict(
            sys.modules,
            {"displaydev.pygamedisplay": None, "displaydev.sdldisplay": sdl_mod},
        ):
            result = AutoDisplay(
                width=160,
                height=120,
                title="sdl",
                quiet=True,
            )
        self.assertIs(result, display)
        self.assertIs(result.get_events, display.get_events)
        sdl_mod.SDLDisplay.assert_called_once()
        kwargs = sdl_mod.SDLDisplay.call_args.kwargs
        self.assertEqual(kwargs["width"], 160)
        self.assertEqual(kwargs["height"], 120)
        self.assertEqual(kwargs["title"], "sdl")

    def _sdl_kwargs(self, env, maximized=False):
        """The SDLDisplay arguments AutoDisplay picks on Linux with ``env`` set
        and the other of WAYLAND_DISPLAY and DISPLAY unset."""
        sdl_mod = types.ModuleType("displaydev.sdldisplay")
        sdl_mod.SDLDisplay = mock.Mock(return_value=mock.Mock(name="SDLDisplay"))
        _sdl2 = types.ModuleType("_sdl2")
        _sdl2.SDL_WINDOW_FULLSCREEN_DESKTOP = 0x1001
        _sdl2.SDL_WINDOW_ALLOW_HIGHDPI = 0x2000
        saved = {name: os.environ.pop(name, None) for name in ("WAYLAND_DISPLAY", "DISPLAY")}
        try:
            with mock.patch.object(ad, "host_kind", return_value="desktop"), mock.patch.object(
                ad.sys, "platform", "linux"
            ), mock.patch.dict(
                sys.modules,
                {"displaydev.pygamedisplay": None, "displaydev.sdldisplay": sdl_mod, "_sdl2": _sdl2},
            ), mock.patch.dict(os.environ, env):
                AutoDisplay(
                    width=800, height=480, title="sdl", scale=2.0, quiet=True, maximized=maximized
                )
        finally:
            for name, value in saved.items():
                if value is not None:
                    os.environ[name] = value
        return sdl_mod.SDLDisplay.call_args.kwargs

    def test_no_desktop_opens_fullscreen_on_the_screens_mode(self):
        kwargs = self._sdl_kwargs({})
        self.assertEqual(kwargs["window_flags"], 0x1001 | 0x2000)
        self.assertEqual(kwargs["scale"], 1.0)

    def test_a_desktop_keeps_a_window(self):
        for env in ({"WAYLAND_DISPLAY": "wayland-0"}, {"DISPLAY": ":0"}):
            kwargs = self._sdl_kwargs(env)
            self.assertNotIn("window_flags", kwargs, env)
            self.assertEqual(kwargs["scale"], 2.0, env)

    def test_a_desktop_window_is_maximised_when_asked(self):
        for maximized in (False, True):
            kwargs = self._sdl_kwargs({"DISPLAY": ":0"}, maximized=maximized)
            self.assertIs(kwargs["maximized"], maximized)
            self.assertEqual(kwargs["scale"], 2.0)

    def test_no_desktop_already_fills_the_screen(self):
        kwargs = self._sdl_kwargs({}, maximized=True)
        self.assertNotIn("maximized", kwargs)
        self.assertEqual(kwargs["window_flags"], 0x1001 | 0x2000)

    def test_win32_prefers_windisplay(self):
        display = mock.Mock(name="WinDisplay")
        display.get_events = mock.Mock()
        win_mod = types.ModuleType("displaydev.windisplay")
        win_mod.WinDisplay = mock.Mock(return_value=display)
        pg_mod = types.ModuleType("displaydev.pygamedisplay")
        pg_mod.PGDisplay = mock.Mock(name="PGDisplay_should_not_be_used")
        with mock.patch.object(ad, "host_kind", return_value="desktop"), mock.patch.object(
            ad.sys, "platform", "win32"
        ), mock.patch("boarddev.env_set") as env_set, mock.patch.dict(
            sys.modules, {"displaydev.windisplay": win_mod, "displaydev.pygamedisplay": pg_mod}
        ):
            result = AutoDisplay(width=10, height=10, quiet=True)
        self.assertIs(result, display)
        win_mod.WinDisplay.assert_called_once()
        pg_mod.PGDisplay.assert_not_called()
        env_set.assert_not_called()
        self.assertFalse(win_mod.WinDisplay.call_args.kwargs["maximized"])

    def test_win32_passes_maximized_to_windisplay(self):
        display = mock.Mock(name="WinDisplay")
        win_mod = types.ModuleType("displaydev.windisplay")
        win_mod.WinDisplay = mock.Mock(return_value=display)
        with mock.patch.object(ad, "host_kind", return_value="desktop"), mock.patch.object(
            ad.sys, "platform", "win32"
        ), mock.patch.dict(sys.modules, {"displaydev.windisplay": win_mod}):
            AutoDisplay(width=10, height=10, quiet=True, maximized=True)
        self.assertTrue(win_mod.WinDisplay.call_args.kwargs["maximized"])

    def test_win32_sets_directsound_when_windisplay_unavailable(self):
        display = mock.Mock(name="PGDisplay")
        display.get_events = mock.Mock()
        pg_mod = types.ModuleType("displaydev.pygamedisplay")
        pg_mod.PGDisplay = mock.Mock(return_value=display)
        with mock.patch.object(ad, "host_kind", return_value="desktop"), mock.patch.object(
            ad.sys, "platform", "win32"
        ), mock.patch("boarddev.env_get", return_value=None) as env_get, mock.patch(
            "boarddev.env_set"
        ) as env_set, mock.patch.dict(
            sys.modules, {"displaydev.windisplay": None, "displaydev.pygamedisplay": pg_mod}
        ):
            AutoDisplay(width=10, height=10, quiet=True)
        env_get.assert_called_with("SDL_AUDIODRIVER")
        env_set.assert_called_once_with("SDL_AUDIODRIVER", "directsound")
        pg_mod.PGDisplay.assert_called_once()

    def test_win32_windisplay_fault_is_raised_not_hidden(self):
        # A WinDisplay that imports but fails to open is a fault to show, not
        # a reason to open a window some other way (or fail later in SDL).
        win_mod = types.ModuleType("displaydev.windisplay")
        win_mod.WinDisplay = mock.Mock(side_effect=OSError("no window class"))
        pg_mod = types.ModuleType("displaydev.pygamedisplay")
        pg_mod.PGDisplay = mock.Mock(name="PGDisplay_should_not_be_used")
        with mock.patch.object(ad, "host_kind", return_value="desktop"), mock.patch.object(
            ad.sys, "platform", "win32"
        ), mock.patch.dict(sys.modules, {"displaydev.windisplay": win_mod, "displaydev.pygamedisplay": pg_mod}):
            with self.assertRaisesRegex(OSError, "no window class"):
                AutoDisplay(width=10, height=10, quiet=True)
        pg_mod.PGDisplay.assert_not_called()

    def test_win32_import_fault_other_than_missing_is_raised(self):
        # An error while importing WinDisplay that isn't "can't import" (a
        # Python whose ctypes lacks a name, say) must reach the caller too.
        finder = mock.Mock(side_effect=AttributeError("module 'ctypes.wintypes' has no attribute 'HCURSOR'"))
        real_import = builtins.__import__

        def fake_import(name, *args, **kwargs):
            if name == "displaydev.windisplay":
                finder()
            return real_import(name, *args, **kwargs)

        with mock.patch.object(ad, "host_kind", return_value="desktop"), mock.patch.object(
            ad.sys, "platform", "win32"
        ), mock.patch.object(builtins, "__import__", fake_import):
            with self.assertRaisesRegex(AttributeError, "HCURSOR"):
                AutoDisplay(width=10, height=10, quiet=True)

    def test_no_backend_error_says_why_each_declined(self):
        with mock.patch.object(ad, "host_kind", return_value="desktop"), mock.patch.object(
            ad.sys, "platform", "win32"
        ), mock.patch("boarddev.env_set"), mock.patch.dict(
            sys.modules, {"displaydev.windisplay": None, "displaydev.pygamedisplay": None}
        ), mock.patch.object(ad, "_make_sdl", side_effect=ad.backends.Decline("no SDL2 here")):
            with self.assertRaises(ImportError) as caught:
                AutoDisplay(width=10, height=10, quiet=True)
        message = str(caught.exception)
        self.assertIn("win: WinDisplay can't be imported", message)
        self.assertIn("pygame: PGDisplay needs pygame", message)

    def test_win32_skips_directsound_for_pyscript(self):
        display = mock.Mock(name="PSDisplay")
        display.get_events = mock.Mock()
        ps_mod = types.ModuleType("displaydev.pyscriptdisplay")
        ps_mod.PSDisplay = mock.Mock(return_value=display)
        with mock.patch.object(ad, "host_kind", return_value="pyscript"), mock.patch.object(
            ad.sys, "platform", "win32"
        ), mock.patch("boarddev.env_set") as env_set, mock.patch.dict(
            sys.modules, {"displaydev.pyscriptdisplay": ps_mod}
        ):
            AutoDisplay(width=10, height=10, canvas_id="c", quiet=True)
        env_set.assert_not_called()

    def test_android_uses_shown_highdpi_flags(self):
        display = mock.Mock(name="AndroidSDLDisplay")
        display.get_events = mock.Mock(name="sdl_get_events")
        android_mod = types.ModuleType("displaydev.androidsdl")
        android_mod.AndroidSDLDisplay = mock.Mock(return_value=display)
        usdl2_mod = types.ModuleType("_sdl2")
        usdl2_mod.SDL_WINDOW_SHOWN = 0x4
        usdl2_mod.SDL_WINDOW_ALLOW_HIGHDPI = 0x2000
        pg_mod = types.ModuleType("displaydev.pygamedisplay")
        pg_mod.PGDisplay = mock.Mock(name="PGDisplay_should_not_be_used")
        with mock.patch.object(ad, "host_kind", return_value="android"), mock.patch.dict(
            sys.modules,
            {
                "_sdl2": usdl2_mod,
                "displaydev.androidsdl": android_mod,
                "displaydev.pygamedisplay": pg_mod,
            },
        ):
            result = AutoDisplay(
                width=720,
                height=1280,
                scale=1.0,
                title="android",
                quiet=True,
            )
        self.assertIs(result, display)
        pg_mod.PGDisplay.assert_not_called()
        kwargs = android_mod.AndroidSDLDisplay.call_args.kwargs
        self.assertEqual(kwargs["width"], 720)
        self.assertEqual(kwargs["height"], 1280)
        self.assertEqual(
            kwargs["window_flags"],
            usdl2_mod.SDL_WINDOW_SHOWN | usdl2_mod.SDL_WINDOW_ALLOW_HIGHDPI,
        )


if __name__ == "__main__":
    unittest.main()
