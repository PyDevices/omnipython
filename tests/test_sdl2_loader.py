# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Check which SDL2 library the Linux ctypes loader opens."""

import ctypes
import sys
import unittest
from importlib.util import module_from_spec, spec_from_file_location
from types import SimpleNamespace
from unittest.mock import call, patch

import _env


@unittest.skipUnless(sys.platform == "linux", "Linux SDL2 loader")
class LinuxSDL2(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = spec_from_file_location("_sdl2_fallback", _env.ROOT / "utils" / "_sdl2.py")
        module = module_from_spec(spec)
        spec.loader.exec_module(module)
        cls.load = staticmethod(module._load_sdl2)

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
