# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Check which SDL renderer hint a window requests under WSL."""

from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest import mock

_TESTS = Path(__file__).resolve().parent
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))
import _env  # noqa: E402, F401

try:
    import _sdl2
    from displaydev import sdldisplay
except ImportError as exc:
    sdldisplay = None
    _SKIP = str(exc)
else:
    _SKIP = ""


@unittest.skipIf(sdldisplay is None, _SKIP)
class TestRendererHint(unittest.TestCase):
    def test_software_hint_is_a_wsl_default(self):
        cases = (
            ("linux", {"WSL_DISTRO_NAME": "Ubuntu"}, True),
            ("linux", {}, False),
            ("linux", {"WSL_DISTRO_NAME": "Ubuntu", "SDL_RENDER_DRIVER": "opengl"}, False),
            ("linux", {"WSL_DISTRO_NAME": "Ubuntu", "SDL_RENDER_DRIVER": ""}, False),
            ("linux", None, False),
            ("win32", {"WSL_DISTRO_NAME": "Ubuntu"}, False),
        )
        for platform, env, expect_hint in cases:
            with self.subTest(platform=platform, env=env):
                os_api = SimpleNamespace() if env is None else SimpleNamespace(getenv=env.get)
                calls = mock.Mock()
                calls.create_renderer = mock.Mock(wraps=_sdl2.SDL_CreateRenderer)
                with mock.patch.object(sdldisplay, "os", os_api), mock.patch.object(
                    sys, "platform", platform
                ), mock.patch.object(_sdl2, "SDL_SetHint", calls.set_hint), mock.patch.object(
                    _sdl2, "SDL_CreateRenderer", calls.create_renderer
                ):
                    display = sdldisplay.SDLDisplay(64, 48, quiet=True, icon=None)
                    display._deinit()
                if expect_hint:
                    calls.set_hint.assert_called_once_with("SDL_RENDER_DRIVER", "software")
                    self.assertEqual(
                        calls.mock_calls[0], mock.call.set_hint("SDL_RENDER_DRIVER", "software")
                    )
                else:
                    calls.set_hint.assert_not_called()
