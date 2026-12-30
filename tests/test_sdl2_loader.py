# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Check which SDL2 library the desktop ctypes loader opens."""

import ctypes
import sys
import unittest
from importlib.util import module_from_spec, spec_from_file_location
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

import _env


def load_fallback():
    spec = spec_from_file_location("_sdl2_fallback", _env.ROOT / "utils" / "_sdl2.py")
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class DarwinSDL2(unittest.TestCase):
    homebrew_paths = (
        "/opt/homebrew/opt/sdl2/lib/libSDL2.dylib",
        "/usr/local/opt/sdl2/lib/libSDL2.dylib",
    )

    def test_loads_homebrew_dylib(self):
        for expected in self.homebrew_paths:
            with self.subTest(path=expected):
                library = Mock()

                def open_library(name):
                    if name == expected:
                        return library
                    raise OSError("missing or wrong architecture")

                with patch.object(sys, "platform", "darwin"), patch.object(
                    ctypes, "CDLL", side_effect=open_library,
                ) as load:
                    self.assertIs(load_fallback()._libSDL2, library)
                    self.assertEqual(load.call_args.args, (expected,))

    def test_missing_dylib_points_to_homebrew(self):
        with patch.object(sys, "platform", "darwin"), patch.object(
            ctypes, "CDLL", side_effect=OSError("missing"),
        ) as load:
            with self.assertRaisesRegex(OSError, r"brew install sdl2"):
                load_fallback()
        self.assertEqual(load.call_args_list, [
            *(call(path) for path in self.homebrew_paths),
            call("libSDL2.dylib"),
        ])


@unittest.skipUnless(sys.platform == "linux", "Linux SDL2 loader")
class LinuxSDL2(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.load = staticmethod(load_fallback()._load_sdl2)

    wheel = SimpleNamespace(get_dllpath=lambda: "/wheel")

    def test_prefers_wheel(self):
        with patch.dict(sys.modules, sdl2dll=self.wheel), patch.object(ctypes, "CDLL") as load:
            self.assertIs(self.load(), load.return_value)
            load.assert_called_once_with("/wheel/libSDL2-2.0.so")

    def test_falls_back_without_wheel(self):
        with patch.dict(sys.modules, sdl2dll=None), patch.object(ctypes, "CDLL") as load:
            self.assertIs(self.load(), load.return_value)
            load.assert_called_once_with("libSDL2-2.0.so.0")

    def test_falls_back_when_wheel_library_cannot_load(self):
        system = object()
        with patch.dict(sys.modules, sdl2dll=self.wheel), patch.object(
            ctypes, "CDLL", side_effect=[OSError("wheel cannot load"), system],
        ) as load:
            self.assertIs(self.load(), system)
            self.assertEqual(load.call_args_list, [call("/wheel/libSDL2-2.0.so"), call("libSDL2-2.0.so.0")])

    def test_error_names_both_install_options(self):
        with patch.dict(sys.modules, sdl2dll=None), patch.object(ctypes, "CDLL", side_effect=OSError("missing")):
            with self.assertRaisesRegex(OSError, r"pip install pysdl2-dll.*system SDL2"):
                self.load()
