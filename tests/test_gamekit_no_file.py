# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""A gamekit script with no file behind it, as `mcuctl run` sends one to a board.

The script's text is never on the board, so gamekit can't read its ``def`` lines and learns
what each hook takes by calling it. The interpreter checks run in the MicroPython unix port
(see ``OMNIPYTHON_MICROPYTHON``); the rest run anywhere.
"""

import builtins
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# `hooks` imports nothing of gamekit's, so it loads on its own, without the gamekit package
# and the pygraphics it needs: CPython here and the MicroPython script below both rely on that.
sys.path.insert(0, str(ROOT / "packages" / "gamekit" / "gamekit"))

import hooks
from _mprun import LIB, need_micropython, run

SCRIPT = r"""
import hooks

seen = []


def update(dt):
    seen.append(("update", dt))


def draw():
    seen.append("draw")


def on_key_down(key):
    seen.append(("down", key))


def on_mouse_down(pos, button=1):
    seen.append(("mouse", pos, button))


def on_key_up(key, mod=0):
    raise TypeError("a mistake in the game's own code")


keys = {"key": 97, "mod": 0, "unicode": "a"}
mouse = {"pos": (1, 2), "button": 3, "rel": (0, 0)}
for _ in range(2):
    hooks.call_hook(on_key_down, keys)
    print("seconds", hooks.call_with_seconds(update, 0.5), hooks.call_with_seconds(draw, 0.5))
    hooks.call_hook(on_mouse_down, mouse)
    hooks.call_hook(draw, mouse)
print(seen)
try:
    hooks.call_hook(on_key_up, keys)
except TypeError as exc:
    print("body error kept:", exc)
"""


class NoFileOnMicroPython(unittest.TestCase):
    def test_hooks_with_parameters_run(self):
        interpreter = need_micropython(self)
        path = f"{ROOT / 'packages' / 'gamekit' / 'gamekit'}:{LIB}"
        result = run(
            [interpreter, "-c", SCRIPT], timeout=120, env={"MICROPYPATH": path}
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.count("seconds True False"), 2, result.stdout)
        expected = "[('down', 97), ('update', 0.5), ('mouse', (1, 2), 3), 'draw', ('down', 97), ('update', 0.5), ('mouse', (1, 2), 3), 'draw']"
        self.assertIn(expected, result.stdout)
        self.assertIn(
            "body error kept: a mistake in the game's own code", result.stdout
        )


class LearnTheNames(unittest.TestCase):
    def setUp(self):
        hooks._learned.clear()
        hooks._takes_seconds.clear()
        hooks._inspect = None

    def test_a_missing_inspect_is_looked_for_once(self):
        class NoParams:
            def __call__(self, *args, **kwargs):
                pass

        asked = []
        real_import = builtins.__import__

        def counting_import(name, *args, **kwargs):
            if name == "inspect":
                asked.append(name)
            return real_import(name, *args, **kwargs)

        saved = sys.modules.get("inspect")
        sys.modules["inspect"] = None  # makes `import inspect` raise ImportError
        builtins.__import__ = counting_import
        try:
            hook = NoParams()
            for _ in range(20):
                self.assertIsNone(hooks._known_params(hook, None))
                hooks.call_hook(hook, {"pos": 1})
                hooks.call_with_seconds(hook, 0.1)
        finally:
            builtins.__import__ = real_import
            if saved is None:
                del sys.modules["inspect"]
            else:
                sys.modules["inspect"] = saved
            hooks._inspect = None
        self.assertEqual(len(asked), 1)

    def test_calls_with_the_names_it_takes_and_remembers_them(self):
        got = []

        def on_mouse_down(pos, button=1):
            got.append((pos, button))

        values = {"pos": (1, 2), "button": 3, "rel": (0, 0)}
        hooks._call_learning(on_mouse_down, values)
        self.assertEqual(got, [((1, 2), 3)])
        self.assertEqual(sorted(hooks._learned[on_mouse_down]), ["button", "pos"])

    def test_a_function_with_no_parameters(self):
        got = []
        hooks._call_learning(lambda: got.append(1), {"pos": 0})
        self.assertEqual(got, [1])

    def test_an_error_in_the_body_is_not_a_binding_failure(self):
        calls = []

        def on_key_down(key):
            calls.append(key)
            raise TypeError("unexpected keyword argument 'zzz'")

        with self.assertRaises(TypeError):
            hooks._call_learning(on_key_down, {"key": 1, "mod": 0})
        self.assertEqual(calls, [1])

    def test_a_name_that_is_never_on_offer_says_how_to_run_it(self):
        def on_key_down(letter):
            pass

        with self.assertRaisesRegex(TypeError, "copy the script to the board"):
            hooks._call_learning(on_key_down, {"key": 1})

    def test_seconds_only_for_a_function_that_takes_them(self):
        got = []
        self.assertTrue(hooks._try_call(lambda dt: got.append(dt), (0.5,), {})[0])
        self.assertFalse(hooks._try_call(lambda: got.append("no"), (0.5,), {})[0])
        self.assertEqual(got, [0.5])


if __name__ == "__main__":
    unittest.main()
