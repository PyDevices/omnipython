# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Check gamekit headless: every Pygame Zero name, hook dispatch, drawing, art, audio and a whole game.

Run ``SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy python -m unittest tests.test_gamekit -v``.
"""

import array
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import types
import unittest
import unittest.mock
import wave
import zlib
from pathlib import Path
from unittest.mock import patch

import _env
import _mprun

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages" / "gamekit"))

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import gamekit
import inputevents as ev
import pygraphics
from gamekit import hooks
from gamekit.art import Art as Picture
from gamekit.canvas import Bitmap, Canvas, _blend565, _budget_variants, _Cache, _variants
from gamekit.colors import rgba
from gamekit.screen import _surface_bitmap
from gamekit.text import KEYWORDS, layout, _measure


class FakeDisplay:
    """What `gamekit.run` needs of a display: a size, ``blit_rect`` and ``show``."""

    def __init__(self, width=320, height=240):
        self.width = width
        self.height = height
        self.shows = 0
        self.frame = None

    def blit_rect(self, buf, x, y, w, h):
        self.frame = bytes(buf)

    def show(self):
        self.shows += 1


class DirectDisplay:
    """A double-buffered display: ``framebuffers()`` names the back buffer, and a flip swaps them."""

    def __init__(self, width=16, height=8):
        self.width = width
        self.height = height
        self.bufs = (bytearray(width * height * 2), bytearray(width * height * 2))
        self.back = 0
        self.blits = 0
        self.flips = 0
        self.waits = 0
        self.shown = []

    def framebuffers(self):
        order = (self.bufs[self.back], self.bufs[1 - self.back])
        return order[0], order[1], self.width * self.height * 2, self.width * 2

    def blit_rect(self, buf, x, y, w, h):
        self.blits += 1

    def show_nowait(self):
        self.shown.append(bytes(self.bufs[self.back]))
        self.back = 1 - self.back
        self.flips += 1
        return True

    def wait_shown(self):
        self.waits += 1


class _Fb:
    """Wraps a framebuffer, adding or hiding ``blit_alpha``."""

    def __init__(self, fb, canvas, alpha):
        self._fb = fb
        self._canvas = canvas
        self.calls = []
        self._alpha = alpha

    def __getattr__(self, name):
        if name == "blit_alpha":
            if not self._alpha:
                raise AttributeError(name)
            return self._blit_alpha
        return getattr(self._fb, name)

    def _blit_alpha(self, mask, x, y, w, h, colour):
        """Record the call and draw it with pygraphics' own ``blit_alpha`` if it has one."""
        from gamekit.canvas import _blend565

        self.calls.append((len(mask), x, y, w, h, colour))
        real = getattr(self._fb, "blit_alpha", None)
        if real is not None:
            real(mask, x, y, w, h, colour)
            return
        buf = self._canvas.buf
        for j in range(h):
            for i in range(w):
                a = mask[j * w + i]
                if a:
                    at = ((y + j) * self._canvas.screen_w + x + i) * 2
                    dst = struct.unpack_from("=H", buf, at)[0]
                    struct.pack_into("=H", buf, at, colour if a == 255 else _blend565(dst, colour, a))


def channels_differ_by_at_most(a, b, limit):
    """True if every RGB565 channel of every pixel in two frames is within ``limit``."""
    if len(a) != len(b):
        return False
    for i in range(0, len(a), 2):
        p = a[i] | (a[i + 1] << 8)
        q = b[i] | (b[i + 1] << 8)
        if abs((p >> 11) - (q >> 11)) > limit or abs(((p >> 5) & 63) - ((q >> 5) & 63)) > limit or abs((p & 31) - (q & 31)) > limit:
            return False
    return True


def non_black(frame):
    """Count the 16-bit pixels that aren't black."""
    return sum(1 for i in range(0, len(frame), 2) if frame[i] or frame[i + 1])


def pixel(frame, width, x, y):
    """Return the native-order RGB565 value at a pixel."""
    at = (y * width + x) * 2
    return struct.unpack_from("=H", frame, at)[0]


def png_bytes(width, height, rows, kind=6):
    """Build a tiny PNG: ``rows`` is a list of rows of ``(r, g, b, a)``."""
    raw = b""
    for row in rows:
        raw += b"\x00" + b"".join(bytes(p) for p in row)

    def chunk(tag, data):
        body = tag + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    head = struct.pack(">IIBBBBB", width, height, 8, kind, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def write_wav(path, hz=22050, ms=100, channels=1):
    frames = int(hz * ms / 1000)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(hz)
        w.writeframes(struct.pack(f"<{frames * channels}h", *[8000 if i % 2 else -8000 for i in range(frames * channels)]))


def make_game_dir(tmp):
    """A folder of art and sound with a red PNG, a blue SVG and a WAV."""
    images = Path(tmp) / "images"
    sounds = Path(tmp) / "sounds"
    images.mkdir()
    sounds.mkdir()
    red = [[(255, 0, 0, 255)] * 4 for _ in range(4)]
    (images / "block.png").write_bytes(png_bytes(4, 4, red))
    half = [[(0, 255, 0, 255), (0, 255, 0, 0)] * 2 for _ in range(4)]
    (images / "ghost.png").write_bytes(png_bytes(4, 4, half))
    (images / "both.png").write_bytes(png_bytes(4, 4, red))
    (images / "both.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="4" height="4"><rect width="4" height="4" fill="#0000ff"/></svg>'
    )
    write_wav(sounds / "beep.wav")
    return Path(tmp)


class Names(unittest.TestCase):
    """Every name a Pygame Zero script uses is there."""

    NAMES = (
        "Actor", "Rect", "ZRect", "screen", "clock", "animate", "sounds", "music", "tone", "keyboard",
        "keys", "mouse", "images", "storage", "exit",
    )
    DRAW = ("line", "rect", "filled_rect", "circle", "filled_circle", "text", "textbox")
    HOOKS = (
        "draw", "update", "on_key_down", "on_key_up", "on_mouse_down", "on_mouse_up", "on_mouse_move",
        "on_music_end",
    )

    def test_builtins(self):
        names = gamekit.builtins_for_game()
        for name in self.NAMES:
            self.assertIn(name, names)
        self.assertEqual(len(self.NAMES), 15)

    def test_exports(self):
        for name in self.NAMES:
            if name != "exit":
                self.assertTrue(hasattr(gamekit, name), name)
        self.assertTrue(callable(gamekit.exit))
        self.assertTrue(callable(gamekit.go))
        self.assertTrue(callable(gamekit.run))

    def test_screen_draw(self):
        for name in self.DRAW:
            self.assertTrue(callable(getattr(gamekit.screen.draw, name)), name)
        for name in ("clear", "fill", "blit"):
            self.assertTrue(callable(getattr(gamekit.screen, name)), name)
        self.assertTrue(hasattr(gamekit.screen, "width") and hasattr(gamekit.screen, "height"))
        self.assertTrue(hasattr(gamekit.screen, "surface") and hasattr(gamekit.screen, "bounds"))

    @staticmethod
    def _recorder(calls, name):
        def hook(*args, **kwargs):
            calls.append(name)
        return hook

    def test_hooks_are_called(self):
        calls = []
        ns = {"WIDTH": 40, "HEIGHT": 30}
        for name in self.HOOKS:
            ns[name] = self._recorder(calls, name)
        game = gamekit.run(ns, display=FakeDisplay(40, 30), start_loop=False)
        game.step()
        game.handle_event(ev.Key(ev.KEYDOWN, "a", 97, 0, 4, None))
        game.handle_event(ev.Key(ev.KEYUP, "a", 97, 0, 4, None))
        game.handle_event(ev.Button(ev.MOUSEBUTTONDOWN, (1, 1), 1, False, None))
        game.handle_event(ev.Button(ev.MOUSEBUTTONUP, (1, 1), 1, False, None))
        game.handle_event(ev.Motion(ev.MOUSEMOTION, (2, 2), (1, 1), (1, 0, 0), False, None))
        for name in ("draw", "update", "on_key_down", "on_key_up", "on_mouse_down", "on_mouse_up", "on_mouse_move"):
            self.assertIn(name, calls)

    def test_music_end_hook(self):
        calls = []
        game = gamekit.run({"WIDTH": 8, "HEIGHT": 8, "on_music_end": lambda: calls.append(1)},
                           display=FakeDisplay(8, 8), start_loop=False)
        game._hook("on_music_end")
        self.assertEqual(calls, [1])

    def test_keys_and_mouse_constants(self):
        for name in ("LEFT", "RIGHT", "UP", "DOWN", "SPACE", "RETURN", "ESCAPE", "A", "Z", "K_0", "K_9", "KP0", "LSHIFT"):
            self.assertTrue(hasattr(gamekit.keys, name), name)
        self.assertEqual((gamekit.mouse.LEFT, gamekit.mouse.MIDDLE, gamekit.mouse.RIGHT), (1, 2, 3))
        self.assertEqual((gamekit.mouse.WHEEL_UP, gamekit.mouse.WHEEL_DOWN), (4, 5))

    def test_text_keywords(self):
        wanted = (
            "fontsize", "fontname", "color", "align", "alpha", "background", "lineheight", "shadow", "scolor",
            "owidth", "ocolor", "gcolor", "width", "topleft", "midtop", "topright", "midleft", "center",
            "midright", "bottomleft", "midbottom", "bottomright",
        )
        for name in wanted:
            self.assertIn(name, KEYWORDS)


class Hooks(unittest.TestCase):
    """Hook arguments come by name, whatever the order."""

    SOURCE = (
        "def on_mouse_down(pos): pass\n"
        "def on_mouse_up(button, pos): pass\n"
        "def on_mouse_move(buttons, rel, pos): pass\n"
        "def on_key_down(): pass\n"
        "def update(): pass\n"
        "def draw(): pass\n"
        "async_value = 3\n"
        "def on_key_up(key, mod=0, unicode=None):\n    pass\n"
    )

    def setUp(self):
        self.table = hooks.parse_defs(self.SOURCE)

    def test_table(self):
        self.assertEqual(list(self.table["on_mouse_up"]), ["button", "pos"])
        self.assertEqual(list(self.table["update"]), [])
        self.assertEqual(list(self.table["on_key_up"]), ["key", "mod", "unicode"])

    def test_dispatch_by_name(self):
        got = {}

        def on_mouse_up(button, pos):
            got["a"] = (button, pos)

        def on_mouse_down(pos):
            got["b"] = pos

        def on_mouse_move(buttons, rel, pos):
            got["c"] = (buttons, rel, pos)

        values = {"pos": (3, 4), "button": 1, "rel": (1, 1), "buttons": {1}, "key": 5, "mod": 0, "unicode": ""}
        hooks.call_hook(on_mouse_up, values, self.table)
        hooks.call_hook(on_mouse_down, values, self.table)
        hooks.call_hook(on_mouse_move, values, self.table)
        self.assertEqual(got["a"], (1, (3, 4)))
        self.assertEqual(got["b"], (3, 4))
        self.assertEqual(got["c"], ({1}, (1, 1), (3, 4)))

    def test_no_args_and_fallback_without_source(self):
        seen = []

        def on_key_down():
            seen.append("down")

        def on_key_up(key):
            seen.append(key)

        hooks.call_hook(on_key_down, {"key": 1, "mod": 0, "unicode": "a"}, None)
        hooks.call_hook(on_key_up, {"key": 9, "mod": 0, "unicode": "a"}, None)
        self.assertEqual(seen, ["down", 9])

    def test_update_with_and_without_dt(self):
        calls = []
        ns = {"WIDTH": 8, "HEIGHT": 8, "update": lambda: calls.append("fixed")}
        ns2 = {"WIDTH": 8, "HEIGHT": 8}
        exec("def update(dt):\n    calls.append(('dt', round(dt, 3)))\n", {"calls": calls}, ns2)  # noqa: S102
        ns2["update"].__globals__["calls"] = calls
        for namespace in (ns, ns2):
            game = gamekit.run(namespace, display=FakeDisplay(8, 8), start_loop=False)
            game.update(0.05)
        self.assertIn(("dt", 0.05), calls)
        self.assertEqual(calls.count("fixed"), 1)

    def test_one_update_per_frame_even_when_early_or_late(self):
        calls = []
        game = gamekit.run({"WIDTH": 8, "HEIGHT": 8, "update": lambda: calls.append(1)},
                           display=FakeDisplay(8, 8), start_loop=False)
        for count, dt in enumerate((0, 0.001, 0.017, 0.1, 10.0), 1):
            game.update(dt)
            self.assertEqual(len(calls), count)

    def test_timer_delivers_full_elapsed_seconds_after_a_stall(self):
        calls = []
        game = gamekit.run({"WIDTH": 8, "HEIGHT": 8, "update": lambda dt: calls.append(dt)},
                           display=FakeDisplay(8, 8), start_loop=False)
        game._last = 100
        with patch("gamekit.runner._ticks_ms", return_value=850):
            game._tick(None)
        self.assertEqual(calls, [0.75])

    def test_fixed60_runs_sixtieths_and_keeps_the_remainder(self):
        calls = []
        game = gamekit.run({"WIDTH": 8, "HEIGHT": 8, "update": lambda dt: calls.append(dt)},
                           display=FakeDisplay(8, 8), start_loop=False, fixed60=True)
        game._decayed = (0.001, 1)  # a step has been timed
        game._frame(0.05)
        self.assertEqual(len(calls), 3)
        self.assertEqual(set(calls), {1 / 60})
        # 0.01 s is 0.6 of a step: nothing runs the first time, one step the second.
        del calls[:]
        game._credit = 0.0
        game._frame(0.01)
        self.assertEqual(len(calls), 0)
        game._frame(0.01)
        self.assertEqual(len(calls), 1)

    def test_fixed60_caps_a_stall_at_a_quarter_second(self):
        calls = []
        game = gamekit.run({"WIDTH": 8, "HEIGHT": 8, "update": lambda: calls.append(1)},
                           display=FakeDisplay(8, 8), start_loop=False, fixed60=True)
        game._decayed = (0.001, 1)
        game._frame(10.0)
        self.assertEqual(len(calls), 15)

    def _game(self, update, **kwargs):
        return gamekit.run({"WIDTH": 8, "HEIGHT": 8, "update": update},
                           display=FakeDisplay(8, 8), start_loop=False, **kwargs)

    def test_a_no_argument_update_steps_at_60_hz_by_default(self):
        calls = []
        game = self._game(lambda: calls.append(1))
        game._decayed = (0.001, 1)
        game._frame(0.1)
        self.assertEqual(len(calls), 6)

    def test_an_update_taking_seconds_runs_once_a_frame_by_default(self):
        calls = []
        game = self._game(lambda dt: calls.append(dt))
        game._frame(0.1)
        game._frame(0.1)
        self.assertEqual(calls, [0.1, 0.1])

    def test_fixed60_true_and_false_override_the_choice(self):
        calls = []
        game = self._game(lambda: calls.append(1), fixed60=False)
        game._frame(0.1)
        self.assertEqual(len(calls), 1)
        del calls[:]
        game = self._game(lambda dt: calls.append(dt), fixed60=True)
        game._decayed = (0.001, 1)
        game._frame(0.1)
        self.assertEqual(len(calls), 6)

    def test_an_update_with_an_optional_seconds_parameter_runs_once_a_frame(self):
        calls = []

        def update(dt=None):
            calls.append(dt)

        game = self._game(update)
        game._frame(0.1)
        self.assertEqual(calls, [0.1])
        # Read from the script's text, as on a board, it is the same answer.
        del calls[:]
        from gamekit.runner import Game
        game = Game({"WIDTH": 8, "HEIGHT": 8, "update": update}, display=FakeDisplay(8, 8),
                    source="def update(dt=None):\n    pass\n")
        game.start()
        game._frame(0.1)
        self.assertEqual(calls, [0.1])

    def test_no_update_draws_without_stepping(self):
        game = gamekit.run({"WIDTH": 8, "HEIGHT": 8}, display=FakeDisplay(8, 8), start_loop=False)
        game._frame(0.1)
        self.assertEqual(game.frames, 1)

    def test_a_slow_update_gets_fewer_steps_instead_of_spiralling(self):
        clock = [0]
        calls = []

        def update():
            clock[0] += 40  # 40 ms of logic, far over a 16.7 ms step
            calls.append(1)

        game = self._game(update)
        steps = []
        with patch("gamekit.runner._ticks_ms", side_effect=lambda: clock[0]):
            dt = 0.1
            for _ in range(10):
                del calls[:]
                game._frame(dt)
                steps.append(len(calls))
                # The next frame lasts as long as this one's logic plus 0.1 s of drawing.
                dt = len(calls) * 0.04 + 0.1
        # One step is taken to time it; after that the logic takes no more than the rest of
        # the frame took (0.1 s, so two steps), not a growing share.
        self.assertEqual(steps[0], 1)
        self.assertLessEqual(max(steps[1:]), 2)
        self.assertGreaterEqual(min(steps), 1)
        self.assertLess(game._credit, 1)

    def test_a_game_too_slow_for_two_steps_runs_once_a_frame_in_real_time(self):
        clock = [0]
        seconds = []
        game = self._game(lambda: clock.__setitem__(0, clock[0] + 200))  # 200 ms of logic
        real = game.update
        game.update = lambda dt: (seconds.append(dt), real(dt))
        with patch("gamekit.runner._ticks_ms", side_effect=lambda: clock[0]):
            game._frame(0.1)  # the cost isn't known yet: steps of 1/60
            del seconds[:]
            for _ in range(3):
                game._frame(0.3)
        # Real elapsed seconds, up to the quarter-second stall limit, one update each.
        self.assertEqual(seconds, [0.25, 0.25, 0.25])

    def test_the_first_frame_takes_one_step_to_time_it(self):
        calls = []
        game = self._game(lambda: calls.append(1))
        game._frame(0.2)
        self.assertEqual(len(calls), 1)
        del calls[:]
        # The credit the first frame left is capped at a quarter second, 15 steps, in all.
        game._frame(0.2)
        self.assertEqual(len(calls), 15)

    def test_unreadable_parameters_are_learned_from_the_first_call(self):
        calls = []
        game = self._game(lambda: calls.append(1))
        game._decayed = (0.001, 1)
        with patch("gamekit.hooks._known_params", return_value=None):
            game._frame(0.1)  # the parameters aren't known: one update, which learns them
            self.assertEqual(len(calls), 1)
            self.assertEqual(game._auto, (None, False))
            del calls[:]
            game._frame(0.1)
            self.assertEqual(len(calls), 6)

    def test_a_fast_update_is_never_capped(self):
        clock = [0]
        calls = []

        def update():
            clock[0] += 2
            calls.append(1)

        game = self._game(update)
        with patch("gamekit.runner._ticks_ms", side_effect=lambda: clock[0]):
            for _ in range(5):
                game._frame(0.1)
        self.assertEqual(len(calls), 30)

    def test_bound_method_drops_self(self):
        class Handler:
            def on_mouse_down(self, pos):
                return pos

        self.assertEqual(list(hooks.params_of(Handler().on_mouse_down)), ["pos"])


class Geometry(unittest.TestCase):
    def test_rect_properties(self):
        r = gamekit.Rect(10, 20, 30, 40)
        self.assertEqual((r.right, r.bottom, r.center), (40, 60, (25, 40)))
        r.center = (0, 0)
        self.assertEqual(r.topleft, (-15, -20))
        r.midbottom = (5, 5)
        self.assertEqual((r.centerx, r.bottom), (5, 5))
        self.assertEqual(tuple(r), (-10, -35, 30, 40))
        self.assertEqual(gamekit.Rect((1, 2), (3, 4)), gamekit.Rect(1, 2, 3, 4))

    def test_rect_collisions(self):
        a = gamekit.Rect(0, 0, 10, 10)
        b = gamekit.Rect(5, 5, 10, 10)
        c = gamekit.Rect(20, 20, 2, 2)
        self.assertTrue(a.colliderect(b))
        self.assertFalse(a.colliderect(c))
        self.assertTrue(a.collidepoint(3, 3) and a.collidepoint((3, 3)))
        self.assertFalse(a.collidepoint(10, 10))
        self.assertEqual(a.collidelist([c, b]), 1)
        self.assertEqual(a.collidelistall([b, c, b]), [0, 2])
        self.assertTrue(gamekit.Rect(0, 0, 20, 20).contains(b))

    def test_rect_moves(self):
        a = gamekit.Rect(0, 0, 10, 10)
        self.assertEqual(a.move(2, 3), gamekit.Rect(2, 3, 10, 10))
        a.move_ip(1, 1)
        self.assertEqual(a.topleft, (1, 1))
        self.assertEqual(a.inflate(4, 6), gamekit.Rect(-1, -2, 14, 16))
        self.assertEqual(a.clamp(gamekit.Rect(0, 0, 5, 5)).size, (10, 10))
        self.assertEqual(a.union(gamekit.Rect(20, 20, 1, 1)), gamekit.Rect(1, 1, 20, 20))
        self.assertIsNot(a.copy(), a)

    def test_zrect_is_float(self):
        z = gamekit.ZRect(0.5, 1.5, 2.5, 3.5)
        self.assertEqual(z.right, 3.0)
        z.centerx = 10.25
        self.assertEqual(z.centerx, 10.25)


class DirectDrawing(unittest.TestCase):
    """A double-buffered display is drawn into directly, with no copy."""

    def test_canvas_wraps_the_back_buffer(self):
        display = DirectDisplay()
        game = gamekit.run({"WIDTH": 16, "HEIGHT": 8, "draw": lambda: gamekit.screen.fill("white")},
                           display=display, start_loop=False)
        game.start()
        self.assertIs(game.canvas.buf, display.bufs[0])
        for n in range(1, 5):
            back = display.back
            game.step()
            self.assertEqual(display.flips, n)
            self.assertEqual(display.waits, n)
            self.assertEqual(display.back, 1 - back)
            self.assertIs(game.canvas.buf, display.bufs[display.back])
            self.assertEqual(pixel(display.shown[-1], 16, 3, 3), 0xFFFF)
        self.assertEqual(display.blits, 0)
        self.assertEqual(non_black(display.bufs[0]) + non_black(display.bufs[1]) > 0, True)

    def test_audio_is_serviced_while_the_present_is_pending(self):
        display = DirectDisplay()
        log = []
        display.show_nowait = lambda f=display.show_nowait: (log.append("show"), f())[1]
        display.wait_shown = lambda f=display.wait_shown: (log.append("wait"), f())[1]
        game = gamekit.run({"WIDTH": 16, "HEIGHT": 8}, display=display, start_loop=False)
        game.start()
        with patch.object(gamekit.audio.engine, "service", lambda *a, **k: log.append("service")):
            game.step()
            game.step()
        self.assertEqual(log, ["show", "service", "wait"] * 2)

    def test_each_frame_shows_what_it_drew(self):
        display = DirectDisplay()
        colours = ["red", "lime", "blue"]
        ns = {"WIDTH": 16, "HEIGHT": 8, "draw": lambda: gamekit.screen.fill(colours[game.frames % 3])}
        game = gamekit.run(ns, display=display, start_loop=False)
        for _ in range(6):
            game.step()
        want = [0xF800, 0x07E0, 0x001F] * 2
        self.assertEqual([pixel(f, 16, 5, 5) for f in display.shown], want)

    def test_letterbox_bars_stay_black_on_both_buffers(self):
        display = DirectDisplay(40, 20)
        game = gamekit.run({"WIDTH": 10, "HEIGHT": 10, "draw": lambda: gamekit.screen.fill("white")},
                           display=display, start_loop=False)
        for _ in range(3):
            game.step()
        for frame in display.shown:
            self.assertEqual(pixel(frame, 40, 0, 10), 0)
            self.assertNotEqual(pixel(frame, 40, 20, 10), 0)

    def test_letterbox_bars_are_painted_once_for_each_buffer(self):
        display = DirectDisplay(40, 20)
        game = gamekit.run({"WIDTH": 10, "HEIGHT": 10, "draw": lambda: gamekit.screen.fill("white")},
                           display=display, start_loop=False)
        for _ in range(3):
            game.step()
        for buf in display.bufs:
            buf[0:2] = b"\xff\xff"
        for _ in range(2):
            game.step()
        # Nothing drew past the canvas, so the frames left the bars alone.
        self.assertEqual([pixel(display.shown[-2], 40, 0, 0), pixel(display.shown[-1], 40, 0, 0)], [0xFFFF, 0xFFFF])

    def test_a_draw_past_the_canvas_gets_its_bars_black_again(self):
        def draw():
            gamekit.screen.fill("white")
            if game.frames % 2:
                gamekit.screen.draw.circle((0, 5), 8, "red")
            else:
                gamekit.screen.draw.text("wide text past the edge", (-20, 2), color="red")

        display = DirectDisplay(40, 20)
        game = gamekit.run({"WIDTH": 10, "HEIGHT": 10, "draw": draw}, display=display, start_loop=False)
        for _ in range(6):
            game.step()
        for frame in display.shown:
            self.assertEqual([pixel(frame, 40, x, y) for x in (0, 5, 34, 39) for y in (0, 5, 10, 15, 19)], [0] * 20)

    def test_a_frame_that_draws_less_keeps_the_last_picture(self):
        display = DirectDisplay()

        def draw():
            if game.frames == 0:
                gamekit.screen.fill("black")
                gamekit.screen.draw.filled_rect(gamekit.Rect(0, 0, 4, 4), "red")
            elif game.frames == 1:
                gamekit.screen.draw.filled_rect(gamekit.Rect(8, 0, 4, 4), "lime")

        game = gamekit.run({"WIDTH": 16, "HEIGHT": 8, "draw": draw}, display=display, start_loop=False)
        for _ in range(4):
            game.step()
        shown = display.shown
        self.assertEqual((pixel(shown[0], 16, 1, 1), pixel(shown[0], 16, 9, 1)), (0xF800, 0))
        # Frame 2 added a sprite and painted nothing else; frame 3 painted nothing at all.
        for frame in shown[1:]:
            self.assertEqual((pixel(frame, 16, 1, 1), pixel(frame, 16, 9, 1)), (0xF800, 0x07E0))
        self.assertEqual(shown[1], shown[2])
        self.assertEqual(shown[2], shown[3])

    def test_a_frame_that_covers_the_canvas_pays_for_no_copy(self):
        display = DirectDisplay()
        game = gamekit.run({"WIDTH": 16, "HEIGHT": 8}, display=display, start_loop=False)
        pending = []
        real_sync = game.canvas.sync

        def spy_sync():
            pending.append(game.canvas._sync_from is not None)
            real_sync()

        game.canvas.sync = spy_sync
        for n in range(6):
            self.assertIsNotNone(game.canvas._sync_from if n else display.bufs[0])
            if n % 2:
                gamekit.screen.fill("red")
            else:
                gamekit.screen.fill("blue", gcolor="white")
            self.assertIsNone(game.canvas._sync_from)
            game.present()
        # present() looked each time, and found nothing left to copy.
        self.assertEqual(pending, [False] * 6)

    def test_only_an_opaque_covering_blit_skips_the_copy(self):
        canvas = Canvas(8, 8, 12, 8)
        front = bytearray(b"\x1f\x00" * 96)
        for w, opacity, alpha, copies in (
            (8, 255, None, 0), (10, 255, None, 0), (7, 255, None, 1), (8, 128, None, 1),
            (10, 255, (bytes(2) + b"\xff" * 8) * 8, 0),
            (10, 255, (bytes(3) + b"\xff" * 7) * 8, 1),
        ):
            with self.subTest(width=w, opacity=opacity):
                canvas.rebind(bytearray(len(front)), sync_from=front)
                bm = gamekit.Bitmap(w, 8, b"\xff\xff" * (w * 8), alpha)
                with patch.object(canvas, "sync", wraps=canvas.sync) as sync:
                    canvas.blit(bm, canvas.ox - max(0, w - 8), 0, opacity)
                self.assertEqual(sync.call_count, copies)
                self.assertIsNone(canvas._sync_from)
                if not copies:
                    self.assertEqual(pixel(canvas.buf, 12, canvas.ox, 0), 0xFFFF)
                    self.assertEqual(pixel(canvas.buf, 12, canvas.ox + 7, 7), 0xFFFF)
                elif w == 7:
                    self.assertEqual(pixel(canvas.buf, 12, canvas.ox + 7, 7), 0x001F)
                elif alpha is not None:
                    self.assertEqual(pixel(canvas.buf, 12, canvas.ox, 0), 0x001F)

    def test_drawing_after_a_fill_does_not_copy_either(self):
        display = DirectDisplay()

        def draw():
            gamekit.screen.fill("white")
            gamekit.screen.draw.filled_rect(gamekit.Rect(0, 0, 4, 4), "red")
            gamekit.screen.draw.line((0, 7), (15, 7), "blue")

        game = gamekit.run({"WIDTH": 16, "HEIGHT": 8, "draw": draw}, display=display, start_loop=False)
        pending = []
        real_sync = game.canvas.sync
        game.canvas.sync = lambda: (pending.append(game.canvas._sync_from is not None), real_sync())
        for _ in range(3):
            game.step()
        self.assertEqual(pending and any(pending), False)
        self.assertGreater(len(pending), 3)

    def test_a_partial_draw_copies_once_before_it_draws(self):
        display = DirectDisplay()
        game = gamekit.run({"WIDTH": 16, "HEIGHT": 8}, display=display, start_loop=False)
        game.step()
        display.shown.clear()
        display.bufs[display.back - 1][:] = bytes([0x34, 0x12]) * 16 * 8
        game.canvas.rebind(display.bufs[display.back], sync_from=display.bufs[display.back - 1])
        game.canvas.pixel(2, 2, "red")
        self.assertIsNone(game.canvas._sync_from)
        self.assertEqual(pixel(game.canvas.buf, 16, 2, 2), 0xF800)
        self.assertEqual(pixel(game.canvas.buf, 16, 3, 2), 0x1234)

    def test_a_single_buffer_display_still_copies(self):
        display = FakeDisplay(8, 8)
        game = gamekit.run({"WIDTH": 8, "HEIGHT": 8}, display=display, start_loop=False)
        game.step()
        self.assertEqual(display.shows, 1)
        self.assertIsInstance(game.canvas.buf, bytearray)

    def test_a_single_framebuffer_display_still_copies(self):
        class One(DirectDisplay):
            def framebuffers(self):
                return self.bufs[0], None, self.width * self.height * 2, self.width * 2

        display = One()
        game = gamekit.run({"WIDTH": 16, "HEIGHT": 8}, display=display, start_loop=False)
        game.step()
        self.assertEqual((display.blits, display.flips), (1, 0))
        self.assertIsNot(game.canvas.buf, display.bufs[0])

    def test_padded_stride_is_not_drawn_directly(self):
        class Padded(DirectDisplay):
            def framebuffers(self):
                return self.bufs[0], self.bufs[1], self.width * self.height * 2, self.width * 2 + 64

        game = gamekit.run({"WIDTH": 16, "HEIGHT": 8}, display=Padded(), start_loop=False)
        game.start()
        self.assertIsNot(game.canvas.buf, game.display.bufs[0])


class BlendMask(unittest.TestCase):
    """``blend_mask`` hands solid-colour masks to ``blit_alpha`` and matches the Python path."""

    def pair(self, w=12, h=8):
        out = []
        for alpha in (False, True):
            c = Canvas(w, h)
            c.fb = _Fb(c.fb, c, alpha)
            c.fb.fill(0x1234)
            out.append(c)
        return out

    def mask(self, w, h):
        return bytes([(i * 37) % 256 for i in range(w * h)])

    def check(self, x, y, mw, mh, rgb, opacity=255):
        slow, fast = self.pair()
        mask = self.mask(mw, mh)
        slow.blend_mask(mask, mw, mh, x, y, rgb, opacity)
        fast.blend_mask(mask, mw, mh, x, y, rgb, opacity)
        # pygraphics rounds a blend as (a + 127) // 255, the Python path as a // 255: one step apart at most.
        self.assertTrue(channels_differ_by_at_most(fast.snapshot(), slow.snapshot(), 1))
        if not hasattr(pygraphics.FrameBuffer, "blit_alpha"):
            self.assertEqual(fast.snapshot(), slow.snapshot())
        return fast.fb.calls

    def test_unclipped_solid_is_one_call_with_the_mask(self):
        calls = self.check(2, 1, 6, 4, (255, 0, 0))
        self.assertEqual(calls, [(24, 2, 1, 6, 4, 0xF800)])

    def test_clipped(self):
        calls = self.check(-2, -1, 6, 4, (0, 255, 0))
        self.assertEqual(calls, [(12, 0, 0, 4, 3, 0x07E0)])
        self.assertEqual(len(self.check(9, 6, 6, 4, (0, 0, 255))), 1)

    def test_opacity_below_255(self):
        calls = self.check(1, 1, 6, 4, (255, 255, 255), 100)
        self.assertEqual(calls, [(24, 1, 1, 6, 4, 0xFFFF)])
        self.check(-3, 2, 6, 4, (255, 128, 0), 40)

    def test_gradient_rows_keep_the_python_path(self):
        rows = [(255, 0, 0), (200, 0, 0), (150, 0, 0), (100, 0, 0)]
        self.assertEqual(self.check(2, 2, 6, 4, rows), [])

    def test_without_blit_alpha_nothing_changes(self):
        slow, _ = self.pair()
        mask = self.mask(6, 4)
        slow.blend_mask(mask, 6, 4, 2, 2, (255, 0, 0))
        self.assertEqual(slow.fb.calls, [])
        frame = slow.snapshot()
        # Every pixel outside the mask keeps the 0x1234 fill; every pixel inside it is the Python blend.
        for y in range(8):
            for x in range(12):
                inside = 2 <= x < 8 and 2 <= y < 6
                a = mask[(y - 2) * 6 + x - 2] if inside else 0
                want = 0x1234 if a == 0 else 0xF800 if a == 255 else _blend565(0x1234, 0xF800, a)
                self.assertEqual(pixel(frame, 12, x, y), want, (x, y))


class Drawing(unittest.TestCase):
    """Drawing lands in the framebuffer at the right place."""

    def setUp(self):
        self.canvas = Canvas(40, 30)
        gamekit.screen.canvas = self.canvas
        gamekit.screen.base = "."

    def px(self, x, y):
        return self.canvas.get_pixel(x, y)

    def test_shapes(self):
        d = gamekit.screen.draw
        gamekit.screen.fill((0, 0, 0))
        d.filled_rect(gamekit.Rect(2, 2, 6, 6), "red")
        d.rect(gamekit.Rect(10, 10, 8, 8), "lime", 1)
        d.line((20, 0), (20, 20), "blue")
        d.filled_circle((30, 20), 4, "white")
        d.circle((30, 8), 4, "yellow")
        self.assertEqual(self.px(4, 4)[0], 248)
        self.assertGreater(self.px(10, 12)[1], 200)
        self.assertEqual(self.px(11, 12), (0, 0, 0))
        self.assertTrue(self.px(20, 10)[2] > 200)
        self.assertEqual(self.px(30, 20)[0] > 240, True)
        self.assertGreater(self.px(30, 4)[0], 240)  # the ring's top
        self.assertEqual(self.px(30, 8), (0, 0, 0))  # its middle is empty

    def test_fill_and_gradient(self):
        gamekit.screen.fill((0, 0, 255), gcolor=(255, 0, 0))
        top = self.px(5, 0)
        bottom = self.px(5, 29)
        self.assertTrue(top[2] > bottom[2])
        self.assertTrue(bottom[0] > top[0])

    def test_text_draws_pixels(self):
        gamekit.screen.fill((0, 0, 0))
        gamekit.screen.draw.text("Hi", (2, 2), fontsize=20, color="white")
        self.assertGreater(non_black(self.canvas.snapshot()), 10)

    def test_every_text_keyword_runs(self):
        """Each of the 20 keywords is accepted, and some change the picture."""
        d = gamekit.screen.draw
        variants = [
            ("fontsize", 24), ("color", "red"), ("align", "right"), ("alpha", 0.5), ("background", "blue"),
            ("lineheight", 2.0), ("shadow", (1, 1)), ("scolor", "gray"), ("owidth", 1), ("ocolor", "red"),
            ("gcolor", "yellow"), ("width", 30), ("topleft", (1, 1)), ("midtop", (20, 1)), ("topright", (39, 1)),
            ("midleft", (1, 15)), ("center", (20, 15)), ("midright", (39, 15)), ("bottomleft", (1, 29)),
            ("midbottom", (20, 29)), ("bottomright", (39, 29)),
        ]
        for key, value in variants:
            gamekit.screen.fill((0, 0, 0))
            extra = {"fontsize": 16, "color": "white"}
            extra[key] = value
            if key == "scolor":
                extra["shadow"] = (1, 1)
            if key in ("ocolor",):
                extra["owidth"] = 1
            if key.startswith(("top", "mid", "bottom", "center")):
                d.text("ab cd", **extra)
            else:
                d.text("ab cd", (2, 2), **extra)
            self.assertGreater(non_black(self.canvas.snapshot()), 0, key)
        self.assertGreaterEqual(len(variants), 20)

    def test_text_shadow_and_outline_add_pixels(self):
        gamekit.screen.fill((0, 0, 0))
        gamekit.screen.draw.text("A", (5, 5), fontsize=20, color="white")
        plain = non_black(self.canvas.snapshot())
        gamekit.screen.fill((0, 0, 0))
        gamekit.screen.draw.text("A", (5, 5), fontsize=20, color="white", owidth=1, ocolor="red")
        outlined = non_black(self.canvas.snapshot())
        gamekit.screen.fill((0, 0, 0))
        gamekit.screen.draw.text("A", (5, 5), fontsize=20, color="white", shadow=(2, 2), scolor="gray")
        shadowed = non_black(self.canvas.snapshot())
        self.assertGreater(outlined, plain)
        self.assertGreater(shadowed, plain)

    def test_background_fills_the_text_box(self):
        gamekit.screen.fill((0, 0, 0))
        gamekit.screen.draw.text("A", (5, 5), fontsize=20, color="white", background="blue")
        self.assertGreater(self.px(5, 5)[2], 200)

    def test_anchor_places_text(self):
        d = gamekit.screen.draw
        gamekit.screen.fill((0, 0, 0))
        d.text("A", bottomright=(40, 30), fontsize=16, color="white")
        frame = self.canvas.snapshot()
        cols = [x for x in range(40) for y in range(30) if self.px(x, y) != (0, 0, 0)]
        self.assertTrue(min(cols) > 20)
        self.assertTrue(frame)

    def test_textbox_fits(self):
        gamekit.screen.fill((0, 0, 0))
        gamekit.screen.draw.textbox("Hello", gamekit.Rect(0, 0, 40, 30), color="white")
        self.assertGreater(non_black(self.canvas.snapshot()), 20)

    def test_surface_blit(self):
        surf = gamekit.Surface((4, 4))
        surf.fill((255, 0, 0))
        gamekit.screen.fill((0, 0, 0))
        gamekit.screen.blit(surf, (10, 10))
        self.assertEqual(self.px(11, 11)[0] > 240, True)
        self.assertEqual(surf.get_size(), (4, 4))
        surf.set_at((0, 0), (0, 255, 0))
        self.assertTrue(surf.get_at((0, 0))[1] > 240)

    def test_named_ttf_font(self):
        candidates = (
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
            Path("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"),
            Path("/usr/share/fonts/TTF/DejaVuSans.ttf"),
        )
        ttf = next((p for p in candidates if p.is_file()), None)
        if ttf is None:
            self.skipTest("no system TTF font available")
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "fonts").mkdir()
            (Path(tmp) / "fonts" / "dj.ttf").write_bytes(ttf.read_bytes())
            gamekit.screen.base = tmp
            gamekit.screen.fill((0, 0, 0))
            gamekit.screen.draw.text("Hg", (2, 2), fontname="dj", fontsize=20, color="white")
            self.assertGreater(non_black(self.canvas.snapshot()), 20)
            gamekit.screen.base = "."

    def test_colors(self):
        self.assertEqual(rgba("orange"), (255, 165, 0, 255))
        self.assertEqual(rgba("#fff")[:3], (255, 255, 255))
        self.assertEqual(rgba("#10203040"), (16, 32, 48, 64))
        self.assertEqual(rgba((1, 2, 3)), (1, 2, 3, 255))
        self.assertEqual(rgba("gray50")[:3], (128, 128, 128))


class FakeAccelerator:
    """Stands in for `pixelops` on a P4: nearest-pixel `srm` and `fill` on RGB565 buffers."""

    HARDWARE = True

    def __init__(self, scalable=True):
        self.scalable = scalable
        self.calls = []

    def srm(self, src, sw, sh, dst, dw, dh, src_rect=None, x=0, y=0, w=0, h=0, hardware=None):
        self.calls.append(("srm", src_rect, (x, y, w, h), hardware))
        sx, sy, cw, ch = src_rect or (0, 0, sw, sh)
        if (cw, ch) != (w, h) and not self.scalable:
            raise OSError("scale is not a multiple of 1/16")
        for j in range(h):
            for i in range(w):
                at = ((sy + j * ch // h) * sw + sx + i * cw // w) * 2
                to = ((y + j) * dw + x + i) * 2
                dst[to:to + 2] = src[at:at + 2]
        return True

    def fill(self, dst, dw, dh, color, x=0, y=0, w=0, h=0):
        self.calls.append(("fill", (x, y, w, h), color))
        value = struct.pack("=H", ((color >> 8) & 0xF800) | ((color >> 5) & 0x07E0) | ((color >> 3) & 0x1F))
        for j in range(h):
            at = ((y + j) * dw + x) * 2
            dst[at:at + w * 2] = value * w


class Accelerated(unittest.TestCase):
    """The P4's pixel accelerator does the clear, the copy and the enlargement."""

    def setUp(self):
        self.ppa = FakeAccelerator()
        self.address = 0
        for name, value in (("_ppa", self.ppa), ("addressof", lambda buf: self.address)):
            patcher = patch.object(gamekit.canvas, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_the_buffer_decides_whether_the_accelerator_is_used(self):
        self.assertTrue(Canvas(8, 8)._accel)
        self.address = 16
        self.assertFalse(Canvas(8, 8)._accel)
        self.address = 0
        # 9 x 7 pixels is not a whole number of cache lines, and the buffer has no room to round up.
        self.assertFalse(Canvas(9, 7)._accel)
        with patch.object(gamekit.canvas, "_ppa", None):
            self.assertFalse(Canvas(8, 8)._accel)

    def test_a_large_clear_is_filled_by_the_accelerator(self):
        c = Canvas(64, 64, 80, 64)
        c.clear((255, 128, 0))
        self.assertEqual(self.ppa.calls, [("fill", (8, 0, 64, 64), 0xFF8000)])
        self.assertEqual(pixel(c.buf, 80, 8, 0), 0xFC00)
        self.assertEqual(pixel(c.buf, 80, 0, 0), 0)

    def test_a_small_clear_stays_on_the_cpu(self):
        c = Canvas(8, 8)
        c.clear("red")
        self.assertEqual(self.ppa.calls, [])
        self.assertEqual(pixel(c.buf, 8, 3, 3), 0xF800)

    def test_a_refused_fill_is_not_hidden(self):
        c = Canvas(64, 64)
        with patch.object(self.ppa, "fill", side_effect=OSError("not aligned")):
            with self.assertRaises(OSError):
                c.clear("red")

    def test_the_shown_picture_is_copied_by_the_accelerator(self):
        front = bytearray(b"\x1f\x00" * (144 * 128))
        c = Canvas(128, 128, 144, 128)
        c.rebind(bytearray(len(front)), sync_from=front)
        c.fill_rect(0, 0, 4, 4, "red")
        self.assertEqual(self.ppa.calls[0], ("srm", (8, 0, 128, 128), (8, 0, 128, 128), True))
        self.assertEqual(pixel(c.buf, 144, 8, 0), 0xF800)
        self.assertEqual(pixel(c.buf, 144, 40, 40), 31)
        # The bars were not copied: each buffer keeps its own.
        self.assertEqual(pixel(c.buf, 144, 0, 0), 0)

    def test_a_small_canvas_copies_on_the_cpu(self):
        front = bytearray(b"\x1f\x00" * 64)
        c = Canvas(8, 8)
        c.rebind(bytearray(128), sync_from=front)
        c.sync()
        self.assertEqual(self.ppa.calls, [])
        self.assertEqual(bytes(c.buf), bytes(front))

    def test_a_rectangle_covering_the_canvas_pays_for_no_copy(self):
        c = Canvas(128, 128)
        c.rebind(bytearray(128 * 128 * 2), sync_from=bytearray(128 * 128 * 2))
        c.fill_rect(0, 0, 128, 128, "red")
        self.assertEqual([call[0] for call in self.ppa.calls], ["fill"])
        c.rebind(bytearray(128 * 128 * 2), sync_from=bytearray(128 * 128 * 2))
        c.fill_rect(0, 0, 128, 64, "red")
        self.assertEqual([call[0] for call in self.ppa.calls], ["fill", "srm", "fill"])

    def test_a_game_smaller_than_the_screen_draws_at_its_own_size(self):
        display = DirectDisplay(16, 8)
        game = gamekit.run({"WIDTH": 8, "HEIGHT": 4, "draw": lambda: gamekit.screen.fill("red")},
                           display=display, start_loop=False)
        self.assertIsNot(game.canvas, game._output)
        self.assertEqual((game.canvas.screen_w, game.canvas.scale), (8, 1))
        self.assertIs(game._output.buf, display.bufs[0])
        game.step()
        shown = display.shown[0]
        self.assertEqual({pixel(shown, 16, x, y) for x in range(16) for y in range(8)}, {0xF800})
        # The next frame goes to the other buffer, and a click lands where the game drew.
        self.assertIs(game._output.buf, display.bufs[1])
        self.assertEqual(game._logical((8, 4)), (4, 2))

    def test_a_ratio_the_accelerator_cannot_make_is_drawn_at_full_size(self):
        self.ppa.scalable = False
        game = gamekit.run({"WIDTH": 8, "HEIGHT": 4}, display=DirectDisplay(16, 8), start_loop=False)
        self.assertIs(game.canvas, game._output)
        self.assertEqual(game.canvas.scale, 2)

    def test_a_game_that_fills_the_screen_has_no_second_canvas(self):
        game = gamekit.run({"WIDTH": 16, "HEIGHT": 8}, display=DirectDisplay(16, 8), start_loop=False)
        self.assertIs(game.canvas, game._output)

    def test_board_touch_and_mouse_use_the_same_enlarged_field(self):
        pixel = (48, 46)
        board = types.SimpleNamespace(display_drv=DirectDisplay(120, 80), touch_read=lambda: pixel)
        hits = []
        ns = {"WIDTH": 40, "HEIGHT": 40, "on_mouse_down": lambda pos, button: hits.append(pos)}
        with patch.dict(sys.modules, {"board_config": board}):
            game = gamekit.run(ns, start_loop=False)
        self.addCleanup(game.close)
        self.assertIsNot(game.canvas, game._output)
        game.poll_events()
        game.handle_event(ev.Button(ev.MOUSEBUTTONDOWN, pixel, gamekit.mouse.LEFT, False, None))
        self.assertEqual(hits, [(14, 23), (14, 23)])

    def test_display_size_copies_the_frame_without_enlarging_it(self):
        display = DirectDisplay(128, 128)
        game = gamekit.run({}, display=display, size="display", start_loop=False)
        self.addCleanup(game.close)
        self.assertIs(game.canvas, game._output)
        game.canvas.fill_rect(0, 0, 4, 4, "red")
        game.step()
        game.step()
        self.assertEqual(display.shown[0], display.shown[1])
        self.assertEqual(pixel(display.shown[1], 128, 0, 0), 0xF800)
        self.assertEqual(self.ppa.calls, [("srm", (0, 0, 128, 128), (0, 0, 128, 128), True)])

    def test_without_the_accelerator_a_game_draws_at_screen_size(self):
        with patch.object(gamekit.canvas, "_ppa", None):
            game = gamekit.run({"WIDTH": 8, "HEIGHT": 4}, display=DirectDisplay(16, 8), start_loop=False)
            self.assertIs(game.canvas, game._output)
            self.assertEqual(game.canvas.scale, 2)


class DrawCaches(unittest.TestCase):
    """Pictures and text a game draws again are built once, within a fixed memory budget."""

    def setUp(self):
        _variants.clear()
        gamekit.text._layouts.clear()
        gamekit.text._fits.clear()
        self.canvas = Canvas(40, 30, 80, 60)
        gamekit.screen.canvas = self.canvas
        gamekit.screen.base = "."

    def tearDown(self):
        _variants.clear()

    def test_a_surface_is_resized_once_while_it_is_unchanged(self):
        surf = gamekit.Surface((4, 4))
        surf.fill((255, 0, 0))
        with patch.object(Bitmap, "scaled", autospec=True, side_effect=Bitmap.scaled) as scaled:
            for _ in range(3):
                gamekit.screen.blit(surf, (10, 10))
        self.assertEqual(scaled.call_count, 1)
        self.assertGreater(self.canvas.get_pixel(11, 11)[0], 240)

    def test_every_way_of_writing_to_a_surface_shows_in_the_next_blit(self):
        surf = gamekit.Surface((4, 4), alpha=True)
        surf.fill((255, 0, 0))
        gamekit.screen.blit(surf, (0, 0))
        edits = (
            lambda: surf.set_at((1, 1), (0, 255, 0)),
            lambda: surf.canvas.pixel(2, 2, (0, 0, 255)),
            lambda: surf.canvas.buf.__setitem__(slice(0, 2), b"\xe0\x07"),
            lambda: surf.mark(3, 3, 1, 1, 0),
            lambda: surf.alpha.__setitem__(slice(0, 4), bytes(4)),
        )
        for edit in edits:
            edit()
            self.canvas.clear((0, 0, 0))
            gamekit.screen.blit(surf, (0, 0))
            cached = self.canvas.snapshot()
            _variants.clear()
            self.canvas.clear((0, 0, 0))
            gamekit.screen.blit(surf, (0, 0))
            self.assertEqual(cached, self.canvas.snapshot())

    def test_a_surface_drawn_into_between_blits_is_not_stale(self):
        surf = gamekit.Surface((4, 4))
        surf.fill((255, 0, 0))
        gamekit.screen.blit(surf, (10, 10))
        self.assertGreater(self.canvas.get_pixel(11, 11)[0], 240)
        surf.canvas.buf[:] = bytes([0xE0, 0x07]) * 16
        gamekit.screen.blit(surf, (10, 10))
        self.assertGreater(self.canvas.get_pixel(11, 11)[1], 240)
        self.assertLess(self.canvas.get_pixel(11, 11)[0], 16)
        surf2 = gamekit.Surface((4, 4), alpha=True)
        surf2.fill((255, 0, 0))
        gamekit.screen.blit(surf2, (20, 10))
        surf2.alpha[:] = bytes(16)
        self.canvas.clear((0, 0, 0))
        gamekit.screen.blit(surf2, (20, 10))
        self.assertEqual(self.canvas.get_pixel(21, 11), (0, 0, 0))

    def test_an_art_variant_is_made_once_and_shared_by_every_use(self):
        bm = Bitmap(4, 4, bytearray(32), None)
        art = Picture("x", (4, 4), bitmap=bm)
        with patch.object(Bitmap, "rotated", autospec=True, side_effect=Bitmap.rotated) as rotated:
            first = art.bitmap(2, 90)
            self.assertIs(art.bitmap(2, 90), first)
            self.assertEqual(rotated.call_count, 1)
            self.assertIsNot(art.bitmap(2, 90, (True, False)), first)
            self.assertIsNot(art.bitmap(2, 180), first)
        self.assertEqual(rotated.call_count, 3)

    def test_the_cache_drops_what_was_used_longest_ago(self):
        cache = _Cache(100, 3)
        cache.put("a", 1, 40)
        cache.put("b", 2, 40)
        cache.get("a")
        cache.put("c", 3, 40)
        self.assertEqual((cache.get("a"), cache.get("b"), cache.get("c")), (1, None, 3))
        cache.put("d", 4, 10)
        cache.put("e", 5, 10)
        self.assertEqual(len(cache.items), 3)
        self.assertLessEqual(cache.size, 100)
        cache.put("huge", 6, 101)
        self.assertIsNone(cache.get("huge"))
        cache.put("c", 7, 20)
        self.assertEqual((cache.get("c"), cache.size), (7, sum(e[1] for e in cache.items.values())))

    def test_art_variants_stay_within_the_budget(self):
        art = Picture("x", (40, 40), bitmap=Bitmap(40, 40, bytearray(3200), None))
        for step in range(0, 360, 3):
            art.bitmap(5, step)
        self.assertLessEqual(_variants.size, _variants.max_bytes)
        self.assertLessEqual(len(_variants.items), _variants.max_items)

    def test_the_budget_follows_the_screen(self):
        with patch.object(_variants, "max_bytes", _variants.max_bytes), patch.object(_variants, "size", 0):
            _budget_variants(320, 240)
            self.assertEqual(_variants.max_bytes, 2 * 1024 * 1024)
            _budget_variants(720, 720)
            self.assertEqual(_variants.max_bytes, 6 * 720 * 720 * 2)
            # A board gives the copies a quarter of its free memory at most, and never under 2 MiB.
            for free, budget in ((16_000_000, 4_000_000), (4_000_000, 2 * 1024 * 1024)):
                with patch("gc.mem_free", return_value=free, create=True):
                    _budget_variants(720, 720)
                self.assertEqual(_variants.max_bytes, budget)

    def test_starting_a_game_budgets_for_its_display(self):
        with patch.object(_variants, "max_bytes", 0), tempfile.TemporaryDirectory() as tmp:
            gamekit.Game({}, base=tmp, display=FakeDisplay(720, 720), events=lambda: None).start()
            self.assertEqual(_variants.max_bytes, 6 * 720 * 720 * 2)

    def test_the_same_text_is_set_once(self):
        font = gamekit.text.get_font(".", None, 16)
        with patch.object(gamekit.text, "_set_text", side_effect=gamekit.text._set_text) as made:
            first = layout(font, "Score 10", None, "left", 1.0)
            self.assertIs(layout(font, "Score 10", None, "left", 1.0), first)
            layout(font, "Score 11", None, "left", 1.0)
            layout(font, "Score 10", 40, "left", 1.0)
            layout(font, "Score 10", None, "center", 1.0)
        self.assertEqual(made.call_count, 4)

    def test_text_in_a_new_colour_reuses_the_mask(self):
        with patch.object(gamekit.text, "_set_text", side_effect=gamekit.text._set_text) as made:
            gamekit.screen.draw.text("Hi", (2, 2), color="red")
            gamekit.screen.draw.text("Hi", (2, 2), color="blue")
        self.assertEqual(made.call_count, 1)
        self.assertGreater(self.canvas.get_pixel(3, 3)[2] + self.canvas.get_pixel(4, 4)[2], 0)

    def test_default_font_fits_two_scores_and_fifteen_pixel_rows(self):
        screen = gamekit.screen
        for size in ((800, 600), (1280, 720)):
            c = screen.canvas = Canvas(800, 600, *size)
            left, top, w, h = screen.draw.text("Computer: 11", center=(180, 20), fontsize=48)
            self.assertGreaterEqual(left, c.ox)
            self.assertGreaterEqual(top, c.oy)
            self.assertLessEqual(left + w, c.dx(400))
            left, top, w, h = screen.draw.text("HORIZONTAL SPEED: -12.34", (570, 10))
            self.assertLessEqual(left + w, c.ox + c.out_w)
            self.assertLessEqual(top + h, c.dy(25))

    def test_measuring_agrees_with_setting_text(self):
        for size in (8, 16, 27, 40):
            font = gamekit.text.get_font(".", None, size)
            for text in ("", "Hi", "Score 10\nBest 20", "a long line that must wrap at the limit", "\n\ntail"):
                for limit in (None, 30, 120):
                    for height in (0.6, 1.0, 1.5):
                        _, w, h = gamekit.text._set_text(font, text, limit, "left", height)
                        self.assertEqual(_measure(font, text, limit, height), (w, h), (size, text, limit, height))

    def test_a_textbox_makes_no_masks_to_find_its_size_and_remembers_it(self):
        box = gamekit.Rect(0, 0, 40, 30)
        with patch.object(gamekit.text, "_set_text", side_effect=gamekit.text._set_text) as made:
            gamekit.screen.draw.textbox("Hello there", box, color="white")
            self.assertEqual(made.call_count, 1)
            with patch.object(gamekit.text, "_measure", side_effect=gamekit.text._measure) as measured:
                gamekit.screen.draw.textbox("Hello there", box, color="white")
            self.assertEqual(measured.call_count, 0)
            self.assertEqual(made.call_count, 1)

    def test_a_textbox_finds_the_size_the_masks_would(self):
        canvas = self.canvas
        for text in ("Hello", "two\nlines of it", "a sentence that wraps inside the box"):
            for w, h in ((40, 30), (20, 12), (38, 8)):
                got = gamekit.text.fit_fontsize(canvas, ".", text, w, h, {})
                low, high = 1, 400
                while low < high:
                    mid = (low + high + 1) // 2
                    font = gamekit.text.get_font(".", None, mid * canvas.scale)
                    _, lw, lh = gamekit.text._set_text(font, text, int(w * canvas.scale), "center", 1.0)
                    if lw <= w * canvas.scale and lh <= h * canvas.scale:
                        low = mid
                    else:
                        high = mid - 1
                self.assertEqual(got, low, (text, w, h))

    def test_text_in_the_cache_stays_within_its_budget(self):
        font = gamekit.text.get_font(".", None, 16)
        for n in range(200):
            layout(font, "Score %d" % n, None, "left", 1.0)
        cache = gamekit.text._layouts
        self.assertLessEqual(len(cache.items), cache.max_items)
        self.assertLessEqual(cache.size, cache.max_bytes)
        big = "x" * 4000
        layout(font, big, None, "left", 1.0)
        self.assertIsNone(cache.get((font, big, None, "left", 1.0)))


class Letterbox(unittest.TestCase):
    def test_one_to_one(self):
        c = Canvas(64, 48, 64, 48)
        self.assertEqual((c.scale, c.ox, c.oy, c.letterboxed), (1, 0, 0, False))

    def test_wide_screen_gets_side_bars(self):
        c = Canvas(100, 100, 320, 240)
        self.assertEqual(c.scale, 2.4)
        self.assertEqual((c.out_w, c.out_h), (240, 240))
        self.assertEqual((c.ox, c.oy), (40, 0))
        self.assertTrue(c.letterboxed)
        self.assertEqual(c.dx(0), 40)
        self.assertEqual(c.dx(100), 280)
        self.assertEqual(c.logical(40, 0), (0.0, 0.0))

    def test_tall_screen_gets_top_bars(self):
        c = Canvas(200, 100, 100, 200)
        self.assertEqual(c.scale, 0.5)
        self.assertEqual((c.ox, c.oy), (0, 75))

    def test_bars_stay_black_and_content_scales(self):
        c = Canvas(10, 10, 40, 20)
        c.clear((255, 255, 255))
        c.fill_rect(0, 0, 10, 10, (255, 0, 0))
        c.bars()
        frame = c.snapshot()
        self.assertEqual(pixel(frame, 40, 0, 10), 0)
        self.assertEqual(pixel(frame, 40, 39, 10), 0)
        self.assertNotEqual(pixel(frame, 40, 20, 10), 0)

    def test_run_scales_the_game(self):
        display = FakeDisplay(200, 100)
        ns = {"WIDTH": 100, "HEIGHT": 100, "draw": lambda: gamekit.screen.fill("white")}
        game = gamekit.run(ns, display=display, start_loop=False)
        game.step()
        self.assertEqual(pixel(display.frame, 200, 5, 50), 0)
        self.assertNotEqual(pixel(display.frame, 200, 100, 50), 0)

    def test_mouse_pos_is_logical(self):
        got = []
        ns = {"WIDTH": 100, "HEIGHT": 100, "on_mouse_down": lambda pos, button: got.append(pos)}
        game = gamekit.run(ns, display=FakeDisplay(200, 100), start_loop=False)
        game.handle_event(ev.Button(ev.MOUSEBUTTONDOWN, (100, 50), 1, False, None))
        self.assertEqual(got[0], (50.0, 50.0))
        game.handle_event(ev.Button(ev.MOUSEBUTTONDOWN, (50, 0), 1, False, None))
        self.assertEqual(got[1], (0.0, 0.0))


class GameSize(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = make_game_dir(tmp.name) / "game.py"

    def run_game(self, source, **kwargs):
        self.path.write_text(source)
        game = gamekit.run(str(self.path), start_loop=False, **kwargs)
        self.addCleanup(game.close)
        return game

    def test_passed_display_size_is_available_to_top_level_actors(self):
        display = FakeDisplay(96, 64)
        with patch.dict(sys.modules, {"board_config": types.SimpleNamespace(display_drv=FakeDisplay(64, 96))}):
            game = self.run_game('ball = Actor("block", pos=(WIDTH // 2, HEIGHT // 2))',
                                 display=display, size="display")
        self.assertIs(game.display, display)
        self.assertEqual(game.ns["ball"].pos, (48, 32))
        self.assertEqual((game.canvas.scale, game.canvas.letterboxed), (1, False))

    def test_display_size_uses_the_board_config_display(self):
        display = FakeDisplay(123, 67)
        with patch.dict(sys.modules, {"board_config": types.SimpleNamespace(display_drv=display)}):
            game = self.run_game("measured = WIDTH, HEIGHT", size="display")
        self.assertIs(game.display, display)
        self.assertEqual(game.ns["measured"], (123, 67))
        self.assertEqual(game.canvas.scale, 1)

    def test_script_can_override_one_seeded_dimension(self):
        game = self.run_game("WIDTH = 40\nmeasured = WIDTH, HEIGHT",
                             display=FakeDisplay(80, 60), size="display")
        self.assertEqual(game.ns["measured"], (40, 60))
        self.assertEqual((game.canvas.width, game.canvas.height), (40, 60))
        self.assertTrue(game.canvas.letterboxed)

    def test_tuple_seeds_dimensions_and_keeps_scaling(self):
        game = self.run_game("measured = WIDTH, HEIGHT", display=FakeDisplay(100, 60), size=(40, 30))
        self.assertEqual(game.ns["measured"], (40, 30))
        self.assertEqual((game.canvas.scale, game.canvas.letterboxed), (2, True))

    def test_display_size_uses_and_closes_the_automatic_desktop_display(self):
        display = FakeDisplay(110, 70)
        display.deinit = unittest.mock.Mock()
        with patch.dict(sys.modules, {"board_config": None}), patch(
            "displaydev.auto.AutoDisplay", return_value=display
        ) as auto, patch("displaydev.auto.host_kind", return_value="desktop"):
            game = self.run_game("measured = WIDTH, HEIGHT", size="display")
            auto.assert_called_once_with(title="gamekit")
        self.assertEqual(game.ns["measured"], (110, 70))
        game.close()
        display.deinit.assert_called_once_with()

    def test_display_size_surfaces_automatic_display_failure(self):
        with patch.dict(sys.modules, {"board_config": None}), patch(
            "displaydev.auto.AutoDisplay", side_effect=RuntimeError("no display backend")
        ):
            with self.assertRaisesRegex(RuntimeError, "no display backend"):
                self.run_game("raise AssertionError('the script ran')", size="display")

    def test_invalid_size_is_rejected_before_running_the_script(self):
        for size in ("desktop", (40,), (40, 0), (40, 30.5)):
            with self.subTest(size=size), self.assertRaisesRegex(ValueError, "size must be"):
                self.run_game("raise AssertionError('the script ran')", size=size)

    def test_game_constructor_keeps_existing_dimensions(self):
        ns = {"WIDTH": 20}
        game = gamekit.Game(ns, base=str(self.path.parent), size=(40, 30))
        self.addCleanup(game.close)
        self.assertEqual((ns["WIDTH"], ns["HEIGHT"]), (20, 30))


class Art(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = make_game_dir(self.tmp.name)
        self.canvas = Canvas(20, 20)
        gamekit.screen.canvas = self.canvas
        gamekit.screen.base = str(self.dir)
        gamekit.images.set_base(str(self.dir))

    def tearDown(self):
        self.tmp.cleanup()

    def test_png_loads_with_size(self):
        art = gamekit.images.block
        self.assertEqual((art.w, art.h), (4, 4))
        self.assertIs(gamekit.images.block, art)
        self.assertIs(gamekit.images["block"], art)

    def test_missing_image_names_it(self):
        with self.assertRaises(KeyError):
            gamekit.images["nothing_here"]
        with self.assertRaises(AttributeError):
            _ = gamekit.images.nothing_here

    def test_png_alpha_is_kept(self):
        gamekit.screen.fill((0, 0, 0))
        gamekit.Actor("ghost", topleft=(0, 0)).draw()
        # Columns 0 and 2 are opaque green, columns 1 and 3 clear.
        self.assertGreater(self.canvas.get_pixel(0, 0)[1], 200)
        self.assertEqual(self.canvas.get_pixel(1, 0), (0, 0, 0))

    def test_svg_wins_over_png(self):
        gamekit.screen.fill((0, 0, 0))
        gamekit.Actor("both", topleft=(0, 0)).draw()
        r, _g, b = self.canvas.get_pixel(1, 1)
        self.assertGreater(b, 200)
        self.assertLess(r, 60)

    def test_png_used_when_no_svg(self):
        gamekit.screen.fill((0, 0, 0))
        gamekit.Actor("block", topleft=(0, 0)).draw()
        r, _g, b = self.canvas.get_pixel(1, 1)
        self.assertGreater(r, 200)
        self.assertLess(b, 60)

    def test_svg_is_drawn_at_screen_scale(self):
        canvas = Canvas(20, 20, 80, 80)
        gamekit.screen.canvas = canvas
        gamekit.screen.fill((0, 0, 0))
        gamekit.Actor("both", topleft=(0, 0)).draw()
        # 4 logical px at 4x is a 16 px square, and all of it is filled.
        frame = canvas.snapshot()
        self.assertEqual(pixel(frame, 80, 15, 15), 0x001F)  # pure blue, inside the 16 px square
        self.assertEqual(pixel(frame, 80, 17, 17), 0)

    def test_actor_width_and_height_scale_the_picture_and_keep_the_anchor(self):
        art = Picture("wide", (16, 8))
        actor = gamekit.Actor(art, pos=(20, 30), width=64)
        self.assertEqual((actor.size, actor.scale), ((64, 32), 4))
        actor.width = 40
        self.assertEqual((actor.size, actor.scale), ((40, 20), 2.5))
        actor.height = 8
        self.assertEqual((actor.size, actor.scale, actor.pos), ((16, 8), 1, (20, 30)))
        actor.angle = 90
        actor.width = 16
        self.assertAlmostEqual(actor.width, 16)
        self.assertAlmostEqual(actor.height, 32)

    def test_actor_rejects_invalid_dimensions(self):
        actor = gamekit.Actor(Picture("wide", (16, 8)))
        for width in (0, -1, float("inf"), float("nan")):
            with self.subTest(width=width), self.assertRaisesRegex(ValueError, "positive and finite"):
                actor.width = width
        self.assertEqual(actor.size, (16, 8))

    def test_actor_width_and_height_still_read_the_turned_bounds(self):
        actor = gamekit.Actor(Picture("wide", (16, 8)), scale=2, angle=90)
        self.assertAlmostEqual(actor.width, 16)
        self.assertAlmostEqual(actor.height, 32)

    def test_svg_actor_draws_at_the_requested_pixel_width(self):
        (self.dir / "images" / "wide.svg").write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" width="4096" height="256">'
            '<rect width="4096" height="256" fill="blue"/></svg>'
        )
        actor = gamekit.Actor("wide", anchor=("left", "top"), width=64)
        for screen_size in ((320, 240), (1280, 800)):
            canvas = Canvas(*screen_size)
            gamekit.screen.canvas = canvas
            for width in (64, 65):
                with self.subTest(screen_size=screen_size, width=width):
                    actor.width = width
                    canvas.clear("black")
                    actor.draw()
                    self.assertEqual(pixel(canvas.buf, canvas.screen_w, width - 1, 1), 0x001F)
                    self.assertEqual(pixel(canvas.buf, canvas.screen_w, width, 1), 0)

    def test_actor_positions(self):
        a = gamekit.Actor("block", pos=(10, 10))
        self.assertEqual(a.center, (10, 10))
        self.assertEqual(a.topleft, (8, 8))
        a.bottomright = (20, 20)
        self.assertEqual(a.pos, (18, 18))
        a.x += 2
        self.assertEqual(a.x, 20)
        self.assertEqual((a.width, a.height), (4, 4))
        self.assertEqual(a.midtop, (20, 16))

    def test_actor_kwargs_and_anchor(self):
        a = gamekit.Actor("block", topleft=(0, 0))
        self.assertEqual(a.center, (2, 2))
        b = gamekit.Actor("block", pos=(10, 10), anchor=("left", "top"))
        self.assertEqual(b.topleft, (10, 10))

    def test_actor_distance_angle_collide(self):
        a = gamekit.Actor("block", pos=(0, 0))
        b = gamekit.Actor("block", pos=(3, 4))
        self.assertAlmostEqual(a.distance_to(b), 5.0)
        self.assertAlmostEqual(a.distance_to((0, 10)), 10.0)
        self.assertAlmostEqual(a.angle_to((0, -10)), 90.0)
        self.assertTrue(a.collidepoint((1, 1)))
        self.assertFalse(a.collidepoint((9, 9)))
        self.assertTrue(a.colliderect(gamekit.Actor("block", pos=(2, 2))))
        self.assertEqual(a.collidelist([gamekit.Rect(50, 50, 1, 1), gamekit.Rect(0, 0, 1, 1)]), 1)
        self.assertEqual(a.collidelistall([gamekit.Rect(0, 0, 1, 1)]), [0])

    def test_actor_angle_scale_opacity(self):
        a = gamekit.Actor("block", pos=(10, 10))
        a.angle = 90
        self.assertEqual(a.angle, 90.0)
        self.assertEqual((a.width, a.height), (4, 4))
        a.scale = 2
        self.assertEqual(a.width, 8)
        a.opacity = 0.5
        gamekit.screen.fill((0, 0, 0))
        a.draw()
        px = self.canvas.get_pixel(10, 10)
        self.assertTrue(80 < px[0] < 180, px)

    def test_actor_image_swap(self):
        a = gamekit.Actor("block", pos=(10, 10))
        a.image = "ghost"
        self.assertEqual(a.image, "ghost")

    def test_actor_subclass(self):
        class Player(gamekit.Actor):
            def __init__(self):
                gamekit.Actor.__init__(self, "block", pos=(5, 5))
                self.lives = 3

            def hurt(self):
                self.lives -= 1
                self.x += 1

        p = Player()
        p.hurt()
        self.assertEqual((p.lives, p.x), (2, 6))
        self.assertIsInstance(p, gamekit.Actor)
        p.draw()

    def test_actor_arbitrary_attributes(self):
        a = gamekit.Actor("block")
        a.speed = 4
        a.tags = ["x"]
        self.assertEqual((a.speed, a.tags), (4, ["x"]))

    def test_rotated_png_grows_bounds_only_in_pixels(self):
        a = gamekit.Actor("block", pos=(10, 10))
        a.angle = 45
        gamekit.screen.fill((0, 0, 0))
        a.draw()
        self.assertGreater(non_black(self.canvas.snapshot()), 5)

    def test_flipped_with_clean_blend_fallback(self):
        c = self.canvas
        self.assertIn(c._blend, (None, False) + ((c._blend,) if callable(c._blend) else ()))


class Timers(unittest.TestCase):
    def setUp(self):
        gamekit.clock.clear()
        gamekit.animate.clear()

    def test_schedule_once(self):
        seen = []
        gamekit.clock.schedule(lambda: seen.append(1), 1.0)
        gamekit.clock.tick(0.5)
        self.assertEqual(seen, [])
        gamekit.clock.tick(0.6)
        self.assertEqual(seen, [1])
        gamekit.clock.tick(5)
        self.assertEqual(seen, [1])

    def test_interval(self):
        seen = []
        gamekit.clock.schedule_interval(lambda: seen.append(1), 0.5)
        for _ in range(10):
            gamekit.clock.tick(0.25)
        self.assertEqual(len(seen), 5)

    def test_unschedule(self):
        seen = []

        def f():
            seen.append(1)

        gamekit.clock.schedule(f, 1)
        gamekit.clock.schedule_interval(f, 1)
        gamekit.clock.unschedule(f)
        gamekit.clock.tick(5)
        self.assertEqual(seen, [])

    def test_schedule_unique(self):
        seen = []

        def f():
            seen.append(1)

        gamekit.clock.schedule_unique(f, 1)
        gamekit.clock.schedule_unique(f, 1)
        gamekit.clock.tick(2)
        self.assertEqual(seen, [1])

    def test_callback_may_reschedule(self):
        seen = []

        def f():
            seen.append(1)
            if len(seen) < 3:
                gamekit.clock.schedule(f, 1)

        gamekit.clock.schedule(f, 1)
        for _ in range(10):
            gamekit.clock.tick(1)
        self.assertEqual(len(seen), 3)


class Tweens(unittest.TestCase):
    def setUp(self):
        gamekit.animate.clear()

    def test_linear_attribute(self):
        class O:
            x = 0.0

        o = O()
        gamekit.animate(o, tween="linear", duration=2, x=10)
        gamekit.animate.tick(1)
        self.assertAlmostEqual(o.x, 5.0)
        gamekit.animate.tick(1)
        self.assertAlmostEqual(o.x, 10.0)

    def test_tuple_target_and_finish(self):
        a = gamekit.Actor.__new__(gamekit.Actor)
        done = []

        class O:
            pos = (0, 0)

        o = O()
        gamekit.animate(o, duration=1, pos=(10, 20), on_finished=lambda: done.append(1))
        gamekit.animate.tick(0.5)
        self.assertEqual(o.pos, (5.0, 10.0))
        gamekit.animate.tick(0.6)
        self.assertEqual(o.pos, (10, 20))
        self.assertEqual(done, [1])
        self.assertIsNotNone(a)

    def test_stop(self):
        class O:
            x = 0

        o = O()
        anim = gamekit.animate(o, duration=1, x=10)
        gamekit.animate.tick(0.5)
        anim.stop()
        gamekit.animate.tick(0.5)
        self.assertAlmostEqual(o.x, 5.0)

    def test_tween_names(self):
        from gamekit import animation

        for name in ("linear", "accelerate", "decelerate", "accel_decel", "in_elastic", "out_elastic",
                     "in_out_elastic", "bounce_start", "bounce_end", "bounce_start_end"):
            fn = animation.TWEENS[name]
            self.assertAlmostEqual(fn(0.0), 0.0, places=6, msg=name)
            self.assertAlmostEqual(fn(1.0), 1.0, places=6, msg=name)

    def test_tweens_have_their_shape(self):
        from gamekit import animation

        self.assertLess(animation.accelerate(0.5), 0.5)
        self.assertGreater(animation.decelerate(0.5), 0.5)
        self.assertAlmostEqual(animation.accel_decel(0.5), 0.5)
        self.assertLess(animation.in_elastic(0.8), 0)
        self.assertGreater(max(animation.out_elastic(i / 20) for i in range(1, 20)), 1.0)

    def test_unknown_tween(self):
        class O:
            x = 0

        with self.assertRaises((ValueError, KeyError)):
            gamekit.animate(O(), tween="nope", x=1)


class Storage(unittest.TestCase):
    def test_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            st = gamekit.Storage()
            st.path = tmp + "/s.json"
            st["score"] = 12
            st["names"] = ["a", "b"]
            st.save()
            with open(st.path) as f:
                self.assertEqual(json.load(f), {"score": 12, "names": ["a", "b"]})
            other = gamekit.Storage()
            other.path = st.path
            other.load()
            self.assertEqual(other["score"], 12)
            other.clear()
            self.assertEqual(len(other), 0)

    def test_missing_file_is_empty(self):
        st = gamekit.Storage()
        st.path = "/nonexistent-folder/none.json"
        st.load()
        self.assertEqual(dict(st), {})

    def test_game_names_the_file_after_the_script(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = gamekit.storage.path
            gamekit.storage.path = None
            try:
                game = gamekit.run({"WIDTH": 8, "HEIGHT": 8, "__file__": tmp + "/snake.py"}, display=FakeDisplay(8, 8),
                                   start_loop=False, base=tmp)
                self.assertTrue(game.started)
                self.assertEqual(gamekit.storage.path, tmp + "/snake.json")
            finally:
                gamekit.storage.path = old


class Sound(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = make_game_dir(self.tmp.name)
        gamekit.sounds.set_base(str(self.dir))
        gamekit.music.set_base(str(self.dir))

    def tearDown(self):
        self.tmp.cleanup()

    def test_sound_object(self):
        snd = gamekit.sounds.beep
        self.assertTrue(callable(snd.play))
        snd.play()
        snd.stop()
        self.assertIs(gamekit.sounds.beep, snd)

    def test_missing_sound(self):
        with self.assertRaises(AttributeError):
            _ = gamekit.sounds.nope

    def test_wav_is_resampled_for_the_mixer(self):
        from gamekit import audio

        rate, channels, bits, body = audio._parse_wav((self.dir / "sounds" / "beep.wav").read_bytes())
        self.assertEqual((rate, channels, bits), (22050, 1, 16))
        data = audio.pcm_for_mixer(rate, channels, bits, body)
        # 100 ms at 44100 Hz stereo is 4410 frames of two samples.
        self.assertEqual(len(data), 4410 * 2)

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg generates the test clips")
    def test_mono_compressed_sounds_mix_to_stereo(self):
        try:
            import audiocore
            import audiomixer
        except ImportError as exc:
            self.skipTest(str(exc))
        from gamekit import audio

        for ext in ("ogg", "mp3"):
            with self.subTest(format=ext), patch.object(audio, "engine", audio._Engine()):
                path = self.dir / "sounds" / f"mono_{ext}.{ext}"
                subprocess.run(
                    ["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                     "sine=frequency=440:sample_rate=44100:duration=0.1", str(path)],
                    check=True, timeout=15,
                )
                mixer = audiomixer.Mixer(voice_count=audio.VOICES, sample_rate=44100, channel_count=2)
                audio.engine.mixer = mixer
                getattr(gamekit.sounds, path.stem).play()
                self.assertEqual(mixer.channel_count, 2)
                # MP3 can start with encoder delay. Read past it.
                heard = False
                for _ in range(12):
                    _, pcm = audiocore.get_buffer(mixer)
                    pcm = memoryview(pcm).cast("B").cast("h")
                    self.assertEqual(len(pcm) % 2, 0)
                    self.assertEqual(list(pcm[::2]), list(pcm[1::2]))
                    heard |= any(pcm[::2])
                self.assertTrue(heard)

    def test_tone_and_music_calls_do_not_raise(self):
        gamekit.tone.play("A4", 0.1)
        gamekit.tone.create("C5", 0.1).play()
        gamekit.music.set_volume(0.5)
        self.assertAlmostEqual(gamekit.music.get_volume(), 0.5)
        gamekit.music.stop()
        self.assertFalse(gamekit.music.is_playing("beep"))
        gamekit.music.pause()
        gamekit.music.unpause()
        gamekit.music.fadeout(0.1)

    def test_note_names(self):
        from gamekit import audio

        self.assertAlmostEqual(audio.note_hz("A4"), 440.0, places=2)
        self.assertAlmostEqual(audio.note_hz("A5"), 880.0, places=2)
        self.assertEqual(audio.note_hz(60), 60.0)  # a number is already hertz


class ControlsCard(unittest.TestCase):
    def test_desktop_prepares_images_one_a_frame_before_audio_plays(self):
        from gamekit import art, audio

        for card in (False, True):
            with self.subTest(card=card), tempfile.TemporaryDirectory() as tmp:
                base = make_game_dir(tmp)
                folder = base / "images"
                (folder / "nested").mkdir()
                (folder / "ghost.png").rename(folder / "nested" / "ghost.png")
                (folder / "broken.bmp").write_bytes(b"not a bitmap")
                for extra in ("extra1", "extra2"):
                    (folder / (extra + ".png")).write_bytes((folder / "block.png").read_bytes())
                script = base / "ready.py"
                script.write_text(
                    "from gamekit.audio import engine\n"
                    "WIDTH, HEIGHT = 40, 30\n"
                    + ("CONTROLS = []\n" if card else "")
                    + 'actor = Actor("block")\n'
                    "engine.ensure()\n"
                    "def draw():\n"
                    "    actor.draw()\n"
                    '    screen.blit("nested/ghost", (8, 8))\n'
                )
                display = FakeDisplay(80, 60)
                events = unittest.mock.Mock(return_value=[])
                output = unittest.mock.Mock()
                engine = audio._Engine()
                ready = []

                def check_output_start():
                    # Every readable picture is ready, and the first game frame is on show.
                    ready.append(sorted(gamekit.images._items))
                    self.assertGreaterEqual(game.frames, 1)

                output.resume.side_effect = check_output_start
                mixer = unittest.mock.Mock()
                mixer.Mixer.return_value.voice = [unittest.mock.Mock() for _ in range(audio.VOICES)]
                with (
                    patch.object(audio, "engine", engine),
                    patch("audiodev.auto.audio_out", return_value=output),
                    patch.dict(sys.modules, {"audiomixer": mixer}),
                    patch.object(art, "load_art", wraps=art.load_art) as load_art,
                ):
                    game = gamekit.run(str(script), display=display, events=events, start_loop=False)
                    try:
                        # A picture a frame: the speaker stays held until all are ready.
                        counts = []
                        for _ in range(8):
                            if output.resume.called:
                                break
                            game.step()
                            counts.append(len(gamekit.images._items))
                            if card and game._controls is not None and game._card_presented:
                                game.handle_event(ev.Key(ev.KEYDOWN, "space", gamekit.keys.SPACE, 0, 0, None))
                        self.assertEqual(ready, [["block", "both", "extra1", "extra2", "nested/ghost"]])
                        self.assertGreater(game.frames, 1)
                        self.assertEqual(counts, sorted(set(counts)))
                        self.assertGreater(len(counts), 1)
                        output.pause.assert_called_once_with()
                        output.play.assert_called_once_with(engine.mixer)
                        with self.assertRaisesRegex(ValueError, "not a BMP file"):
                            gamekit.images.get("broken")
                        self.assertIs(game.ns["actor"]._art, gamekit.images.block)
                        self.assertIsNotNone(art._variants.get((gamekit.images["nested/ghost"], 2000, 0, None)))
                        # Once the speaker plays, a frame decodes and sizes nothing.
                        load_art.reset_mock()
                        with patch.object(art.Art, "_make", autospec=True, side_effect=art.Art._make) as make:
                            game.step()
                        load_art.assert_not_called()
                        make.assert_not_called()
                    finally:
                        game.close()

    def test_script_controls_are_drawn_before_the_first_game_frame(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "card.py"
            script.write_text(
                'WIDTH = 320\nHEIGHT = 240\nTITLE = "Asteroids"\n'
                'CONTROLS = [("Arrows", "move"), ("Space", "fire")]\n'
                'def draw():\n    raise AssertionError("the game started early")\n'
            )
            display = FakeDisplay()
            with unittest.mock.patch.object(gamekit.screen.draw, "text", wraps=gamekit.screen.draw.text) as draw:
                game = gamekit.run(
                    str(script), display=display, events=lambda: [ev.Quit(ev.QUIT)],
                    touch=True, frames=1,
                )
            self.assertFalse(game.running)
            self.assertEqual(game.frames, 0)
            self.assertEqual(display.shows, 1)
            labels = [call.args[0] for call in draw.call_args_list]
            self.assertEqual(labels, [
                "Asteroids", "Arrows", "move", "Space", "fire",
                "Touches act as the arrows and space", "Key, tap or pad button to start",
            ])

    def test_waiting_leaves_the_full_frame_limit_for_play(self):
        display = FakeDisplay()
        seen = []
        key = ev.Key(ev.KEYDOWN, "space", gamekit.keys.SPACE, 0, 0, None)
        batches = iter(([], [], [], [key]))
        game = gamekit.run({
            "WIDTH": 160, "HEIGHT": 120, "CONTROLS": [],
            "draw": lambda: seen.append("game"),
        }, display=display, events=lambda: next(batches, None), frames=3, fps=1000)
        self.assertEqual(game.frames, 3)
        self.assertEqual(display.shows, 4)
        self.assertEqual(seen, ["game"] * 3)

    def test_display_without_an_event_source_skips_the_card(self):
        display = FakeDisplay()
        seen = []
        game = gamekit.run({
            "CONTROLS": [("Space", "Fire")],
            "draw": lambda: seen.append("game"),
        }, display=display, frames=2, fps=1000)
        self.assertEqual(seen, ["game", "game"])
        self.assertEqual(game.frames, 2)
        self.assertEqual(display.shows, 2)

    def test_host_can_pass_a_dismissal_event_directly(self):
        display = FakeDisplay()
        game = gamekit.run({"CONTROLS": []}, display=display, events=lambda: [], start_loop=False)
        self.addCleanup(game.close)
        game.step()
        game.step()
        self.assertEqual(game.frames, 0)
        self.assertEqual(display.shows, 1)
        game.handle_event(ev.Key(ev.KEYDOWN, "space", gamekit.keys.SPACE, 0, 0, None))
        game.step()
        self.assertEqual(game.frames, 1)
        self.assertEqual(display.shows, 2)

    def test_game_without_controls_draws_immediately(self):
        seen = []
        gamekit.run({"draw": lambda: seen.append("game")}, display=FakeDisplay(), frames=1)
        self.assertEqual(seen, ["game"])

    def test_dismissal_batch_is_consumed_and_later_input_reaches_the_game(self):
        seen = []
        key = ev.Key(ev.KEYDOWN, "space", gamekit.keys.SPACE, 0, 0, None)
        click = ev.Button(ev.MOUSEBUTTONDOWN, (20, 20), 1, False, None)
        tap = ev.Finger(ev.FINGERDOWN, (0.9, 0.9), 1, None)
        pad = ev.JoyButtonDown(ev.JOYBUTTONDOWN, 0, 0)
        for event in (key, click, tap, pad):
            with self.subTest(event=event):
                seen.clear()
                if event is pad:
                    batches = iter(([pad, pad], [ev.JoyButtonUp(ev.JOYBUTTONUP, 0, 0), pad]))
                else:
                    batches = iter(([event, click], [key]))
                display = FakeDisplay()
                game = gamekit.run({
                    "WIDTH": 320, "HEIGHT": 240, "CONTROLS": [],
                    "on_key_down": lambda key: seen.append(key),
                    "on_key_up": lambda key: seen.append(("up", key)),
                    "on_mouse_down": lambda button: seen.append(button),
                    "update": lambda dt: seen.append("update"),
                    "draw": lambda: seen.append("draw"),
                }, display=display, events=lambda batches=batches: next(batches),
                    touch=True, frames=1, start_loop=False)
                self.addCleanup(game.close)
                self.assertEqual(display.shows, 0)
                game.step()
                self.assertEqual(seen, [])
                self.assertEqual(game.frames, 0)
                game.step()
                self.assertEqual(seen, ["draw"])
                self.assertEqual(game.frames, 1)
                self.assertFalse(gamekit.keyboard.space)
                game.step()
                self.assertEqual(seen, ["draw", gamekit.keys.SPACE, "update", "draw"])
                self.assertEqual(game.frames, 2)

    def test_unmapped_pad_button_dismisses_card_but_axis_and_hat_wait(self):
        batches = iter((
            [ev.JoyAxisMotion(ev.JOYAXISMOTION, 0, 0, 1.0), ev.JoyHatMotion(ev.JOYHATMOTION, 0, 0, (1, 0))],
            [ev.JoyButtonDown(ev.JOYBUTTONDOWN, 0, 6)],
        ))
        game = gamekit.run({"CONTROLS": []}, display=FakeDisplay(), events=lambda: next(batches),
                           start_loop=False, gamepad=None)
        self.addCleanup(game.close)
        game.step()
        game.step()
        self.assertEqual(game.frames, 0)
        game.step()
        self.assertEqual(game.frames, 1)

    def test_malformed_controls_raise_before_opening_the_display(self):
        for controls in (None, "Arrows", [("Arrows",)], [("Arrows", 1)], ["ab"]):
            with self.subTest(controls=controls), unittest.mock.patch.object(
                gamekit.runner, "_open_display", return_value=FakeDisplay()
            ) as open_display:
                with self.assertRaisesRegex(TypeError, "CONTROLS.*\\(control, action\\)"):
                    gamekit.run({"CONTROLS": controls}, start_loop=False)
                open_display.assert_not_called()


class GameClose(unittest.TestCase):
    def test_close_before_start(self):
        game = gamekit.Game({}, display=FakeDisplay())
        game.close()
        game.step()
        self.assertFalse(game.started)
        self.assertFalse(game.running)
        self.assertIsNone(gamekit.screen.canvas)

    def test_close_twice_leaves_the_next_game_running(self):
        display = FakeDisplay(32, 24)
        first = gamekit.run({}, display=display, start_loop=False)
        first.close()
        second = gamekit.run({}, display=display, start_loop=False)
        self.addCleanup(second.close)
        first.close()
        self.assertFalse(first.running)
        self.assertTrue(second.running)
        self.assertIs(gamekit.screen.canvas, second.canvas)
        second.step()
        self.assertEqual(second.frames, 1)

    def test_display_ownership(self):
        from displaydev import auto

        for source in ("caller", "board", "desktop"):
            with self.subTest(source=source):
                display = FakeDisplay(32, 24)
                display.deinit = unittest.mock.Mock()
                board = types.SimpleNamespace(display_drv=display if source == "board" else None)
                passed = display if source == "caller" else None
                with (
                    patch.dict(sys.modules, {"board_config": board}),
                    patch.object(auto, "AutoDisplay", return_value=display) as open_display,
                ):
                    game = gamekit.run({}, display=passed, frames=1)
                    game.close()
                self.assertIs(game.display, display)
                self.assertIsNone(gamekit.screen.canvas)
                if source == "desktop":
                    open_display.assert_called_once()
                    display.deinit.assert_called_once()
                else:
                    open_display.assert_not_called()
                    display.deinit.assert_not_called()

    def test_close_releases_audio_and_caches_before_the_next_game(self):
        import audiodev.auto
        import boarddev
        from gamekit import audio, text

        engine = audio._Engine()
        first_out, second_out = [unittest.mock.Mock(pumped=False) for _ in range(2)]
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.dict(sys.modules, {
                "audiomixer": types.SimpleNamespace(Mixer=lambda **_: FakeMixer()),
                "audiocore": types.SimpleNamespace(RawSample=lambda pcm, **_: pcm),
            }),
            patch.object(audio, "engine", engine),
            patch.object(boarddev, "audio_provider", return_value=None),
            patch.object(audiodev.auto, "audio_out", capability=ANY_RATE,
                         side_effect=[first_out, second_out]) as open_out,
            patch.object(gamekit.runner, "_desktop", return_value=False),
        ):
            base = make_game_dir(folder)
            (base / "music").mkdir()
            (base / "music" / "beep.wav").write_bytes((base / "sounds" / "beep.wav").read_bytes())
            display = FakeDisplay(48, 32)
            game = gamekit.run({}, base=folder, display=display, start_loop=False)
            try:
                audio.music.play("beep")
                audio.sounds.beep.play(loops=-1)
                self.assertTrue(audio.music.is_playing())
                self.assertIs(engine.out, first_out)
                gamekit.images.block.bitmap(2, 0)
                gamekit.screen.draw.textbox("Play", (0, 0, 48, 32))
                caches = {
                    "scaled pictures": _variants.items,
                    "fonts": text._font_cache,
                    "text layouts": text._layouts.items,
                    "textbox sizes": text._fits.items,
                    "images": gamekit.images._items,
                    "sounds": audio.sounds._items,
                }
                for name, cache in caches.items():
                    self.assertTrue(cache, name)
                self.assertIsNotNone(audio.music._path)
            finally:
                game.close()
            for name, cache in caches.items():
                self.assertFalse(cache, name)
            self.assertIsNone(audio.music._path)
            self.assertFalse(audio.music.is_playing())
            self.assertIsNone(gamekit.screen.canvas)
            self.assertEqual(first_out.method_calls[-2:], [
                unittest.mock.call.stop(), unittest.mock.call.close(),
            ])
            second = gamekit.run({}, base=folder, display=display, start_loop=False)
            try:
                audio.sounds.beep.play()
                game.close()
                self.assertEqual(open_out.call_count, 2)
                self.assertIs(engine.out, second_out)
                second_out.play.assert_called_once_with(engine.mixer)
                second_out.stop.assert_not_called()
            finally:
                second.close()

    def test_close_forgets_the_game_hooks(self):
        from gamekit import hooks

        def update(dt):
            pass

        def draw():
            pass

        # As on a board running a .mpy: nothing can read the parameters, so gamekit learns them.
        with patch.object(hooks, "_known_params", return_value=None):
            game = gamekit.run({"update": update, "draw": draw}, display=FakeDisplay(32, 24),
                               start_loop=False)
            try:
                game.step()
                self.assertIn(update, hooks._takes_seconds)
            finally:
                game.close()
        self.assertFalse(hooks._learned)
        self.assertFalse(hooks._takes_seconds)

    def test_quit_skips_draw_in_host_and_automatic_frames(self):
        for mode in ("step", "automatic", "fixed60"):
            with self.subTest(mode=mode):
                draw = unittest.mock.Mock()
                display = FakeDisplay(32, 24)
                with patch.object(gamekit.runner, "_ticks_ms", side_effect=range(0, 1000, 20)):
                    game = gamekit.run(
                        {"draw": draw}, display=display, events=lambda: [ev.Quit(ev.QUIT)],
                        start_loop=mode != "step", fixed60=mode == "fixed60", frames=1,
                    )
                try:
                    if mode == "step":
                        game.step()
                    draw.assert_not_called()
                    self.assertFalse(game.running)
                    self.assertEqual(display.shows, 0)
                finally:
                    game.close()

    def test_step_closes_when_update_or_draw_raises(self):
        for hook in ("update", "draw"):
            with self.subTest(hook=hook):
                def fail():
                    raise RuntimeError("broken hook")

                game = gamekit.run({hook: fail}, display=FakeDisplay(32, 24), start_loop=False)
                self.addCleanup(game.close)
                with self.assertRaisesRegex(RuntimeError, "broken hook"):
                    game.step()
                self.assertFalse(game.running)
                self.assertIsNone(gamekit.screen.canvas)
                self.assertIsNone(gamekit.audio.engine._output_hold)


class Input(unittest.TestCase):
    def make(self, **ns):
        ns.setdefault("WIDTH", 100)
        ns.setdefault("HEIGHT", 100)
        return gamekit.run(ns, display=FakeDisplay(100, 100), start_loop=False, touch=ns.pop("touch", False))

    def key(self, game, code, down=True, name=""):
        game.handle_event(ev.Key(ev.KEYDOWN if down else ev.KEYUP, name, code, 0, 0, None))

    def test_keyboard_held_state(self):
        game = self.make()
        self.key(game, gamekit.keys.LEFT)
        self.assertTrue(gamekit.keyboard.left)
        self.assertTrue(gamekit.keyboard[gamekit.keys.LEFT])
        self.assertFalse(gamekit.keyboard.right)
        self.key(game, gamekit.keys.LEFT, False)
        self.assertFalse(gamekit.keyboard.left)

    def test_key_hook_gets_the_key(self):
        got = []
        game = self.make(on_key_down=lambda key: got.append(key))
        self.key(game, gamekit.keys.SPACE)
        self.assertEqual(got, [gamekit.keys.SPACE])

    def test_wheel_is_a_button(self):
        got = []
        game = self.make(on_mouse_down=lambda pos, button: got.append(button))
        game.handle_event(ev.Wheel(ev.MOUSEWHEEL, False, 0, 1, 0, 1, False, None))
        game.handle_event(ev.Wheel(ev.MOUSEWHEEL, False, 0, -1, 0, -1, False, None))
        self.assertEqual(got, [gamekit.mouse.WHEEL_UP, gamekit.mouse.WHEEL_DOWN])

    def test_gamepad_maps_to_keys(self):
        game = self.make()
        game.handle_event(ev.JoyButtonDown(ev.JOYBUTTONDOWN, 0, 0))
        self.assertTrue(gamekit.keyboard.space)
        game.handle_event(ev.JoyHatMotion(ev.JOYHATMOTION, 0, 0, (-1, 0)))
        self.assertTrue(gamekit.keyboard.left)
        game.handle_event(ev.JoyHatMotion(ev.JOYHATMOTION, 0, 0, (0, 0)))
        self.assertFalse(gamekit.keyboard.left)
        game.handle_event(ev.JoyAxisMotion(ev.JOYAXISMOTION, 0, 0, 0.9))
        self.assertTrue(gamekit.keyboard.right)
        game.handle_event(ev.JoyAxisMotion(ev.JOYAXISMOTION, 0, 0, 0.1))
        self.assertFalse(gamekit.keyboard.right)

    def test_gamepad_holds_key_until_every_button_releases(self):
        pad = gamekit.GamepadMap()
        space = gamekit.keys.SPACE
        self.assertEqual(pad.feed(ev.JoyButtonDown(ev.JOYBUTTONDOWN, 1, 0)), [(space, True)])
        self.assertEqual(pad.feed(ev.JoyButtonDown(ev.JOYBUTTONDOWN, 1, 1)), [])
        self.assertEqual(pad.feed(ev.JoyButtonUp(ev.JOYBUTTONUP, 1, 0)), [])
        self.assertEqual(pad.feed(ev.JoyButtonDown(ev.JOYBUTTONDOWN, 2, 1)), [])
        self.assertEqual(pad.feed(ev.JoyButtonUp(ev.JOYBUTTONUP, 1, 1)), [])
        self.assertEqual(pad.feed(ev.JoyButtonUp(ev.JOYBUTTONUP, 2, 1)), [(space, False)])

    def test_gamepad_keeps_hat_and_stick_holds_separate(self):
        pad = gamekit.GamepadMap()
        right = gamekit.keys.RIGHT
        self.assertEqual(pad.feed(ev.JoyHatMotion(ev.JOYHATMOTION, 1, 0, (1, 0))), [(right, True)])
        self.assertEqual(pad.feed(ev.JoyAxisMotion(ev.JOYAXISMOTION, 1, 0, 1.0)), [])
        self.assertEqual(pad.feed(ev.JoyHatMotion(ev.JOYHATMOTION, 1, 0, (0, 0))), [])
        self.assertEqual(pad.feed(ev.JoyAxisMotion(ev.JOYAXISMOTION, 1, 0, 0.0)), [(right, False)])

    def test_gamepad_uses_custom_button_map(self):
        seen = []
        escape = gamekit.keys.ESCAPE
        pad = gamekit.GamepadMap(buttons={6: escape})
        game = gamekit.run({"on_key_down": lambda key: seen.append(key)}, display=FakeDisplay(),
                           start_loop=False, gamepad=pad)
        self.addCleanup(game.close)
        self.assertIs(game.gamepad, pad)
        game.handle_event(ev.JoyButtonDown(ev.JOYBUTTONDOWN, 0, 0))
        game.handle_event(ev.JoyButtonDown(ev.JOYBUTTONDOWN, 0, 6))
        self.assertEqual(seen, [escape])
        self.assertEqual(gamekit.GamepadMap(buttons={}).feed(ev.JoyButtonDown(ev.JOYBUTTONDOWN, 0, 0)), [])

    def test_gamepad_none_emits_no_keys(self):
        seen = []
        game = gamekit.run({"on_key_down": lambda key: seen.append(key)}, display=FakeDisplay(),
                           start_loop=False, gamepad=None)
        self.addCleanup(game.close)
        game.handle_event(ev.JoyButtonDown(ev.JOYBUTTONDOWN, 0, 0))
        game.handle_event(ev.JoyHatMotion(ev.JOYHATMOTION, 0, 0, (-1, 0)))
        game.handle_event(ev.JoyAxisMotion(ev.JOYAXISMOTION, 0, 1, -1.0))
        self.assertEqual(seen, [])
        self.assertIsNone(game.gamepad)

    def test_gamepad_drop_releases_only_keys_owed(self):
        pad = gamekit.GamepadMap()
        pad.feed(ev.JoyButtonDown(ev.JOYBUTTONDOWN, 1, 0))
        pad.feed(ev.JoyButtonDown(ev.JOYBUTTONDOWN, 2, 0))
        pad.feed(ev.JoyHatMotion(ev.JOYHATMOTION, 1, 0, (-1, 0)))
        pad.feed(ev.JoyAxisMotion(ev.JOYAXISMOTION, 1, 1, 1.0))
        self.assertCountEqual(pad.drop(1), [(gamekit.keys.LEFT, False), (gamekit.keys.DOWN, False)])
        self.assertEqual(pad.drop(1), [])
        self.assertEqual(pad.drop(2), [(gamekit.keys.SPACE, False)])
        self.assertEqual(pad.feed(ev.JoyButtonDown(ev.JOYBUTTONDOWN, 1, 0)), [(gamekit.keys.SPACE, True)])

    def test_touch_maps_to_keys(self):
        game = self.make(touch=True)
        game.handle_event(ev.Finger(ev.FINGERDOWN, (0.1, 0.5), 1, None))
        self.assertTrue(gamekit.keyboard.left)
        game.handle_event(ev.Finger(ev.FINGERUP, (0.1, 0.5), 1, None))
        self.assertFalse(gamekit.keyboard.left)
        game.handle_event(ev.Finger(ev.FINGERDOWN, (0.9, 0.9), 2, None))
        self.assertTrue(gamekit.keyboard.space)

    def test_board_touch_is_the_left_button(self):
        read = unittest.mock.Mock(side_effect=[(10, 20), (10, 20), OSError(), (30, 40), None, None])
        board = types.SimpleNamespace(touch_read=read)
        got = []
        with patch.dict(sys.modules, {"board_config": board}):
            game = self.make(on_mouse_down=lambda pos, button: got.append(("down", pos, button)),
                             on_mouse_move=lambda pos, buttons: got.append(("move", pos, sorted(buttons))),
                             on_mouse_up=lambda pos, button: got.append(("up", pos, button)))
        self.addCleanup(game.close)
        for _ in range(6):
            game.poll_events()
        left = gamekit.mouse.LEFT
        self.assertEqual(got, [("down", (10, 20), left), ("move", (30, 40), [left]), ("up", (30, 40), left)])

    def test_board_touch_rotates_to_display_pixels(self):
        display = FakeDisplay(100, 60)
        display.rotation = 90
        for table, expected in ((None, (20, 53)), ((0, 3, 6, 5), (79, 6))):
            with self.subTest(table=table):
                board = types.SimpleNamespace(display_drv=display, touch_read=lambda: (6, 20),
                                              touch_rotation_table=table)
                hits = []
                with patch.dict(sys.modules, {"board_config": board}):
                    game = gamekit.run({"on_mouse_down": lambda pos: hits.append(pos)},
                                       size="display", start_loop=False)
                self.addCleanup(game.close)
                game.poll_events()
                self.assertEqual(hits, [expected])

    def test_board_touch_uses_only_the_primary_contact(self):
        samples = iter([((10, 20, 5, 9), (70, 80, 5, 1)), [(10, 20), (75, 85)], []])
        board = types.SimpleNamespace(touch_read=lambda: next(samples))
        got = []
        with patch.dict(sys.modules, {"board_config": board}):
            game = self.make(on_mouse_down=lambda pos: got.append(("down", pos)),
                             on_mouse_move=lambda pos: got.append(("move", pos)),
                             on_mouse_up=lambda pos: got.append(("up", pos)))
        self.addCleanup(game.close)
        for _ in range(3):
            game.poll_events()
        self.assertEqual(got, [("down", (10, 20)), ("up", (10, 20))])

    def test_quit_stops(self):
        game = self.make()
        game.handle_event(ev.Quit(ev.QUIT))
        self.assertFalse(game.running)

    def test_exit_ends_the_loop(self):
        from gamekit import runner

        count = []
        now = [0]

        def fake_ticks():
            now[0] += 20
            return now[0]

        def update():
            count.append(1)
            gamekit.exit()

        old_ticks = runner._ticks_ms
        old_sleep = runner._sleep_ms
        runner._ticks_ms = fake_ticks
        runner._sleep_ms = lambda ms: None
        try:
            game = gamekit.run({"WIDTH": 8, "HEIGHT": 8, "update": update}, display=FakeDisplay(8, 8), frames=20)
        finally:
            runner._ticks_ms = old_ticks
            runner._sleep_ms = old_sleep
        self.assertEqual(len(count), 1)
        self.assertIsNotNone(game)


SAMPLE = """
import pgzrun

WIDTH = 160
HEIGHT = 120
TITLE = "Sample"

state = "title"
score = 0
log = []
player = Actor("block", pos=(20, 100))
coin = Actor("ghost", pos=(120, 100))


def draw():
    screen.fill((10, 20, 60))
    if state == "title":
        screen.draw.text("PRESS SPACE", center=(80, 60), fontsize=20, color="white")
    else:
        player.draw()
        coin.draw()
        screen.draw.text("Score %d" % score, topleft=(4, 4), fontsize=14, color="yellow")


def update(dt):
    global state, score
    if state == "play":
        if keyboard.right:
            player.x += 60 * dt
        if player.colliderect(coin):
            score += 1
            coin.x = 20
            sounds.beep.play()


def on_key_down(key):
    global state
    log.append(key)
    if state == "title" and key == keys.SPACE:
        state = "play"


def on_mouse_down(pos, button):
    log.append((pos, button))


pgzrun.go()
"""


class WholeGame(unittest.TestCase):
    """A script run from a file, frame by frame."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = make_game_dir(self.tmp.name)
        self.script = str(self.dir / "sample.py")
        Path(self.script).write_text(SAMPLE)
        self.display = FakeDisplay(320, 240)
        self.game = gamekit.run(self.script, display=self.display, start_loop=False, base=str(self.dir))
        self.ns = self.game.ns

    def tearDown(self):
        self.tmp.cleanup()

    def test_first_frame_is_the_title(self):
        self.game.step()
        self.assertEqual(self.display.shows, 1)
        self.assertGreater(non_black(self.display.frame), 100)
        self.assertEqual(self.ns["state"], "title")

    def test_timer_scheduled_at_the_top_level_survives_start(self):
        script = Path(self.tmp.name) / "timer.py"
        script.write_text(
            "WIDTH = 8\nHEIGHT = 8\nseen = []\n"
            "clock.schedule_interval(lambda: seen.append(1), 0.5)\n"
        )
        game = gamekit.run(str(script), display=FakeDisplay(8, 8), start_loop=False, base=self.tmp.name)
        game.step(0.5)
        game.step(0.5)
        self.assertEqual(game.ns["seen"], [1, 1])

    def test_pgzrun_import_works_without_the_real_one(self):
        self.assertNotIn("pgzrun", sys.modules)
        self.assertTrue(self.game.started)

    def test_state_transition_and_play(self):
        self.game.step()
        title = self.display.frame
        self.game.handle_event(ev.Key(ev.KEYDOWN, "space", gamekit.keys.SPACE, 0, 0, None))
        self.game.handle_event(ev.Key(ev.KEYDOWN, "right", gamekit.keys.RIGHT, 0, 0, None))
        self.assertEqual(self.ns["state"], "play")
        x0 = self.ns["player"].x
        for _ in range(60):
            self.game.step()
        self.assertGreater(self.ns["player"].x, x0 + 30)
        self.assertNotEqual(self.display.frame, title)
        self.assertEqual(self.ns["log"], [gamekit.keys.SPACE, gamekit.keys.RIGHT])

    def test_collecting_a_coin(self):
        self.game.handle_event(ev.Key(ev.KEYDOWN, "space", gamekit.keys.SPACE, 0, 0, None))
        self.game.handle_event(ev.Key(ev.KEYDOWN, "right", gamekit.keys.RIGHT, 0, 0, None))
        for _ in range(240):
            self.game.step()
            if self.ns["score"]:
                break
        self.assertEqual(self.ns["score"], 1)
        self.assertEqual(self.ns["coin"].x, 20)

    def test_mouse_position_scaled_to_the_game(self):
        self.game.handle_event(ev.Button(ev.MOUSEBUTTONDOWN, (320, 240), 1, False, None))
        self.assertEqual(self.ns["log"][-1], ((160.0, 120.0), 1))

    def test_title_text_is_centred(self):
        self.game.step()
        w = 320
        cols = [x for x in range(w) for y in (120, 121, 122, 123, 124, 125) if pixel(self.display.frame, w, x, y) > 0xA000]
        self.assertTrue(cols)
        self.assertLess(abs((min(cols) + max(cols)) / 2 - 160), 40)

    def test_frame_loop_with_a_frame_limit(self):
        game = gamekit.run(self.script, display=FakeDisplay(320, 240), frames=3, base=str(self.dir))
        self.assertEqual(game.frames, 3)

    def test_events_callable_feeds_the_loop(self):
        queue = [[ev.Key(ev.KEYDOWN, "space", gamekit.keys.SPACE, 0, 0, None)], []]
        game = gamekit.run(self.script, display=FakeDisplay(320, 240), events=lambda: queue.pop(0) if queue else [],
                           frames=2, base=str(self.dir))
        self.assertEqual(game.ns["state"], "play")


class PlantedFaults(unittest.TestCase):
    """A check that has only passed proves nothing: break a thing and see the test notice."""

    def test_wrong_hook_table_is_noticed(self):
        got = []
        table = hooks.parse_defs("def on_mouse_up(button, pos): pass\n")
        hooks.call_hook(lambda pos, button: got.append((pos, button)), {"pos": 1, "button": 2}, None)
        self.assertEqual(got, [(1, 2)])
        # By name the two orders agree. By position they would not.
        swapped = []
        hooks.call_hook(lambda button, pos: swapped.append((button, pos)), {"pos": 1, "button": 2}, table)
        self.assertEqual(swapped, [(2, 1)])
        self.assertNotEqual(swapped[0], (1, 2))

    def test_blank_frame_is_detected(self):
        display = FakeDisplay(16, 16)
        game = gamekit.run({"WIDTH": 16, "HEIGHT": 16, "draw": lambda: None}, display=display, start_loop=False)
        game.step()
        self.assertEqual(non_black(display.frame), 0)


def adam7_png(width, height, pixel_at):
    """Build an interlaced 8-bit RGBA PNG whose pixel ``(x, y)`` is ``pixel_at(x, y)``."""
    passes = ((0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4), (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2))
    raw = b""
    for x0, y0, dx, dy in passes:
        for y in range(y0, height, dy):
            row = b"".join(bytes(pixel_at(x, y)) for x in range(x0, width, dx))
            if row:
                raw += b"\x00" + row

    def chunk(tag, data):
        body = tag + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    head = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 1)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def bmp_bytes(width, height, bits, pixel_at):
    """Build a bottom-up BMP of 24 or 32 bits a pixel; ``pixel_at(x, y)`` gives ``(r, g, b, a)``."""
    step = bits // 8
    stride = ((width * bits + 31) // 32) * 4
    body = b""
    for y in range(height - 1, -1, -1):
        row = b""
        for x in range(width):
            r, g, b, a = pixel_at(x, y)
            row += bytes((b, g, r, a)[:step])
        body += row + b"\x00" * (stride - len(row))
    head = struct.pack("<2sIHHI", b"BM", 54 + len(body), 0, 0, 54)
    info = struct.pack("<IiiHHIIiiII", 40, width, height, 1, bits, 0, len(body), 0, 0, 0, 0)
    return head + info + body


class RealGameFixes(unittest.TestCase):
    """Faults found by running Pygame Zero's own examples and Code the Classics."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = make_game_dir(self.tmp.name)
        gamekit.screen.canvas = Canvas(20, 20)
        gamekit.images.set_base(str(self.dir))

    def tearDown(self):
        self.tmp.cleanup()

    def test_interlaced_png_decodes_with_its_alpha(self):
        pix = lambda x, y: (x * 30, y * 30, 0, 255 if x % 2 else 0)
        bm = gamekit.art.load_png(adam7_png(9, 7, pix))
        self.assertEqual((bm.w, bm.h), (9, 7))
        for x, y in ((0, 0), (1, 0), (8, 6), (4, 3), (3, 5)):
            value = bm.pix[(y * 9 + x) * 2] | (bm.pix[(y * 9 + x) * 2 + 1] << 8)
            self.assertEqual(value >> 11, (x * 30) >> 3, (x, y))
            self.assertEqual((value >> 5) & 63, (y * 30) >> 2, (x, y))
            self.assertEqual(bm.alpha[y * 9 + x], 255 if x % 2 else 0, (x, y))

    def test_bmp_24_and_32_bit(self):
        pix = lambda x, y: (x * 60, y * 60, 255, 255)
        for bits in (24, 32):
            bm = gamekit.art.load_bmp(bmp_bytes(3, 2, bits, pix))
            self.assertEqual((bm.w, bm.h, bm.alpha), (3, 2, None), bits)
            value = bm.pix[(1 * 3 + 2) * 2] | (bm.pix[(1 * 3 + 2) * 2 + 1] << 8)
            self.assertEqual(value, ((120 & 0xF8) << 8) | ((60 & 0xFC) << 3) | (255 >> 3), bits)

    def test_bmp_with_transparency_keeps_alpha(self):
        bm = gamekit.art.load_bmp(bmp_bytes(2, 1, 32, lambda x, y: (255, 0, 0, 0 if x else 255)))
        self.assertEqual(list(bm.alpha), [255, 0])

    def test_images_find_a_bmp(self):
        (self.dir / "images" / "tile.bmp").write_bytes(bmp_bytes(2, 2, 24, lambda x, y: (0, 255, 0, 255)))
        art = gamekit.images.tile
        self.assertEqual((art.w, art.h), (2, 2))

    def test_update_gets_seconds_whatever_the_parameter_is_called(self):
        seen = []
        source = "def update(deltatime):\n    seen.append(deltatime)\n"
        ns = {"WIDTH": 8, "HEIGHT": 8, "seen": seen}
        exec(source, ns)  # noqa: S102
        game = gamekit.run(ns, display=FakeDisplay(8, 8), start_loop=False)
        game.table = gamekit.parse_defs(source)
        game.update(0.5)
        self.assertEqual(seen, [0.5])

    def test_storage_keeps_keys_the_script_set_before_start(self):
        path = self.dir / "game.json"
        path.write_text('{"best": 7}')
        old = gamekit.storage.path
        gamekit.storage.clear()
        try:
            gamekit.storage.path = str(path)
            gamekit.storage.setdefault("best", 0)
            gamekit.storage.setdefault("fresh", 1)
            gamekit.storage.load()
            self.assertEqual(dict(gamekit.storage), {"best": 7, "fresh": 1})
        finally:
            gamekit.storage.path = None
            gamekit.storage.clear()
            gamekit.storage.path = old

    def test_get_at_off_the_surface_raises_index_error(self):
        surface = gamekit.Surface((4, 4))
        surface.fill((10, 20, 30))
        self.assertEqual(len(surface.get_at((3, 3))), 3)
        for pos in ((4, 0), (0, 4), (-1, 0)):
            with self.assertRaises(IndexError):
                surface.get_at(pos)

    def test_surface_fill_a_rect_only(self):
        surface = gamekit.Surface((8, 8))
        surface.fill((0, 0, 0))
        surface.fill((255, 0, 0), rect=gamekit.Rect(2, 2, 2, 2))
        self.assertGreater(surface.get_at((2, 2))[0], 200)
        self.assertEqual(surface.get_at((5, 5)), (0, 0, 0))

    def test_modules_the_script_imports_see_the_game_names_until_close(self):
        import builtins

        marker = object()
        self.assertFalse(hasattr(builtins, "Actor"))
        game = gamekit.run({"WIDTH": 8, "HEIGHT": 8}, display=FakeDisplay(8, 8), start_loop=False)
        try:
            self.assertIs(builtins.Actor, gamekit.Actor)
            self.assertIs(eval("Actor", {"__builtins__": builtins.__dict__}), gamekit.Actor)
        finally:
            game.close()
        self.assertFalse(hasattr(builtins, "Actor"))
        del marker

    def test_a_looping_run_removes_them_when_it_ends(self):
        import builtins

        gamekit.run({"WIDTH": 8, "HEIGHT": 8}, display=FakeDisplay(8, 8), frames=2)
        self.assertFalse(hasattr(builtins, "Actor"))


class BlitBlend(unittest.TestCase):
    """The exact ``FrameBuffer.blit_blend(buf, alpha, x, y, w, h, scale, scale_y, angle, opacity)`` calls."""

    def setUp(self):
        self.canvas = Canvas(40, 40)
        gamekit.screen.canvas = self.canvas
        self.calls = []
        real = self.canvas.fb

        class Spy:
            def __getattr__(spy, name):
                return getattr(real, name)

            def blit_blend(spy, *args, **kwargs):
                self.calls.append((args, kwargs))
                return real.blit_blend(*args, **kwargs)

        self.canvas.fb = Spy()
        if not hasattr(real, "blit_blend"):
            self.skipTest("this pygraphics has no blit_blend")

    def square(self, alpha=True):
        pix = bytearray(b"\xff\xff" * 16)
        return gamekit.Bitmap(4, 4, pix, bytearray([255] * 16) if alpha else None)

    def lit_box(self):
        """``(left, top, right, bottom)`` of the pixels that aren't black, or None."""
        frame = self.canvas.snapshot()
        w = self.canvas.screen_w
        lit = [(i // 2 % w, i // 2 // w) for i in range(0, len(frame), 2) if frame[i] or frame[i + 1]]
        if not lit:
            return None
        xs = [x for x, _ in lit]
        ys = [y for _, y in lit]
        return (min(xs), min(ys), max(xs), max(ys))

    def test_blit_passes_the_full_signature_with_opacity(self):
        self.canvas.blit(self.square(), 3, 3, 100)
        args, kwargs = self.calls[0]
        self.assertEqual(kwargs, {})
        self.assertEqual(args[2:], (3, 3, 4, 4, 1.0, None, 0.0, 100))

    def test_turned_blit_passes_scale_angle_and_opacity(self):
        self.assertTrue(self.canvas.blit_turned(self.square(), 20, 20, 2.0, 30, 200))
        args, _kwargs = self.calls[0]
        self.assertEqual(args[4:6], (4, 4))
        self.assertEqual(args[6:], (2.0, 2.0, 30, 200))

    def test_flip_is_a_negative_scale(self):
        self.canvas.blit_turned(self.square(), 20, 20, 1.0, 0, 255, (True, False))
        self.assertEqual(self.calls[0][0][6:8], (-1.0, 1.0))

    def test_turned_square_covers_the_diamond_it_should(self):
        self.canvas.blit_turned(self.square(), 20, 20, 3.0, 45, 255)
        self.assertEqual(self.canvas.get_pixel(20, 20), (248, 252, 248))
        # A 12 px square turned 45 degrees reaches about 8.5 px up from its centre, not 6.
        self.assertNotEqual(self.canvas.get_pixel(20, 12), (0, 0, 0))
        self.assertEqual(self.canvas.get_pixel(13, 13), (0, 0, 0))

    def test_turned_sprite_clips_to_the_letterbox_without_shifting(self):
        bm = self.square()
        reference = Canvas(20, 20)
        reference.blit_turned(bm, 10, 10, 6.0, 45, 255)
        canvas = Canvas(20, 20, 40, 20)
        for _ in range(2):
            canvas.rebind(bytearray(40 * 20 * 2))
            self.assertTrue(canvas.blit_turned(bm, 20, 10, 6.0, 45, 255))
            for y in range(20):
                row = memoryview(canvas.buf)[y * 80:(y + 1) * 80]
                self.assertEqual(row[:20], bytes(20))
                self.assertEqual(row[20:60], reference.buf[y * 40:(y + 1) * 40])
                self.assertEqual(row[60:], bytes(20))

    def test_clipped_alpha_blit_keeps_the_source_stride(self):
        bm = gamekit.Bitmap(4, 4, struct.pack("<16H", *range(1, 17)), b"\x00\xff" * 8)
        for screen_w, screen_h in ((12, 8), (8, 12)):
            for dx, dy in ((-1, -2), (5, 6)):
                with self.subTest(panel=(screen_w, screen_h), origin=(dx, dy)):
                    native = Canvas(8, 8, screen_w, screen_h)
                    fallback = Canvas(8, 8, screen_w, screen_h)
                    fallback._blend = False
                    with patch("gamekit.canvas._unpack_from", side_effect=AssertionError("software sprite loop")):
                        native.blit(bm, native.ox + dx, native.oy + dy)
                    fallback.blit(bm, fallback.ox + dx, fallback.oy + dy)
                    self.assertEqual(native.snapshot(), fallback.snapshot())

    def test_it_declines_without_the_method(self):
        self.canvas._blend = False
        front = bytearray(self.canvas.buf)
        self.canvas._sync_from = front
        self.assertFalse(self.canvas.blit_turned(self.square(), 20, 20, 2.0, 30, 255))
        self.assertIs(self.canvas._sync_from, front)
        self.assertEqual(self.calls, [])

    def test_an_actor_turned_uses_the_native_path_and_matches_the_baked_one(self):
        tmp = tempfile.TemporaryDirectory()
        try:
            base = make_game_dir(tmp.name)
            gamekit.images.set_base(str(base))
            actor = gamekit.Actor("block", pos=(20, 20))
            actor.angle = 30
            gamekit.screen.fill((0, 0, 0))
            actor.draw()
            self.assertEqual(len(self.calls), 1)
            native = self.lit_box()
            self.canvas._blend = False
            gamekit.screen.fill((0, 0, 0))
            actor.draw()
            baked = self.lit_box()
            self.assertIsNotNone(native)
            for got, want in zip(native, baked):
                self.assertLessEqual(abs(got - want), 2, (native, baked))
        finally:
            tmp.cleanup()


class BatchedSprites(unittest.TestCase):
    """A frame's sprites reach ``blit_batch`` in one call and look as they do when drawn one by one."""

    SIZES = ((40, 30, 40, 30), (40, 30, 40, 40), (40, 30, 70, 45))

    def setUp(self):
        if not hasattr(pygraphics.FrameBuffer, "blit_batch"):
            self.skipTest("this pygraphics has no blit_batch")
        self.even = gamekit.Art("even4", (6, 6), bitmap=Bitmap(6, 6, bytearray(range(40, 112)), bytearray([0, 40, 128, 255] * 9)))
        self.odd = gamekit.Art("odd4", (5, 5), bitmap=Bitmap(5, 5, bytearray(range(100, 150)), None))

    def scene(self, canvas):
        gamekit.screen.canvas = canvas
        canvas.clear((8, 16, 24))
        for pos in ((8, 6), (15, 10), (-1, 8), (14.5, 21.25)):
            gamekit.Actor(self.even, pos=pos).draw()  # whole pixels, a fraction, and half off the edge
        gamekit.Actor(self.odd, pos=(9, 20)).draw()
        gamekit.Actor(self.even, pos=(30, 22), opacity=0.5).draw()
        gamekit.Actor(self.odd, pos=(22, 14), scale=2.5).draw()
        canvas.blit(self.even.source, canvas.ox + 2, canvas.oy + 2, 90)

    def frame(self, size, batched):
        canvas = Canvas(*size[:2], size[2], size[3])
        calls = []
        real = Canvas._draw_batch
        with patch.object(Canvas, "_draw_batch", lambda c, fb, rows: (calls.append(len(rows)), real(c, fb, rows))[1]), \
                patch.object(Canvas, "_probe_batch", lambda c: batched):
            canvas._begin_draw()
            self.scene(canvas)
            canvas._end_draw()
        canvas.bars()
        return canvas.snapshot(), calls

    def test_batched_pixels_match_immediate_ones(self):
        _variants.clear()
        for size in self.SIZES:
            want, none = self.frame(size, False)
            got, calls = self.frame(size, True)
            self.assertEqual((got, none, calls), (want, [], [8]), size)
        kept = len(_variants.items)
        self.frame(self.SIZES[0], True)
        self.assertEqual((kept > 0, len(_variants.items)), (True, kept))  # scaled pixels are made once

    def test_reading_a_pixel_draws_what_is_queued_first(self):
        canvas = gamekit.screen.canvas = Canvas(40, 30)
        canvas._begin_draw()
        canvas.blit(Bitmap(2, 2, bytearray(b"\xff\xff" * 4), None), 5, 5)
        self.assertEqual(canvas.get_pixel(5, 5), (248, 252, 248))
        canvas.blit(Bitmap(1, 1, bytearray(b"\x1f\x00"), None), 5, 5)
        canvas._end_draw()
        self.assertEqual(canvas.get_pixel(5, 5), (0, 0, 248))

    def test_an_actor_keeps_its_record_between_frames_but_not_within_one(self):
        canvas = gamekit.screen.canvas = Canvas(40, 30)
        seen = []
        actor = gamekit.Actor(self.even, pos=(10, 10))
        canvas._begin_draw()  # the first one tries the capability
        canvas._end_draw()
        with patch.object(Canvas, "_draw_batch", lambda c, fb, rows: seen.append([(id(r), r[2]) for r in rows])):
            for step in range(2):
                canvas._begin_draw()
                for x in (10, 20):
                    actor.x = x + step
                    actor.draw()
                canvas._end_draw()
        first, second = seen
        self.assertEqual([x for _, x in first + second], [7, 17, 8, 18])
        self.assertEqual((first[0][0] == first[1][0], first[1][0] == second[0][0]), (False, True))

    def test_without_a_batch_every_draw_is_immediate(self):
        canvas = gamekit.screen.canvas = Canvas(40, 30)
        with patch.object(Canvas, "_probe_batch", lambda c: False):
            canvas._begin_draw()
            self.assertIsNone(canvas._batch)
            gamekit.Actor(self.even, pos=(10, 10)).draw()
            self.assertNotEqual(pixel(canvas._buf, 40, 10, 10), 0)


class BatchedShapes(unittest.TestCase):
    """Lines, rectangles, circles and masks join the batch and look as they do drawn one by one."""

    SIZES = BatchedSprites.SIZES

    def setUp(self):
        if Canvas(8, 8)._probe_batch() != 2:
            self.skipTest("this pygraphics draws no shapes in a batch")

    def scene(self, canvas):
        gamekit.screen.canvas = canvas
        canvas.clear((8, 16, 24))
        canvas.line(2, 3, 30, 12, "white")
        canvas.line(5, 25, 8, 2, "red", 3)
        canvas.fill_rect(10, 5, 12, 9, "blue")
        canvas.fill_rect(-4, 20, 14, 30, "green")  # half off the canvas
        canvas.rect_outline(3, 4, 20, 16, "yellow", 2)
        canvas.circle(20, 15, 7, "white")
        canvas.circle(30, 20, 5, "red", filled=True)
        canvas.circle(2, 28, 9, "white", 2)
        canvas.fill_rect(12, 8, 10, 10, (255, 255, 255, 128))
        gamekit.screen.draw.text("Hi", (4, 10), color="white", fontsize=12)

    def frame(self, size, level):
        canvas = Canvas(*size[:2], size[2], size[3])
        calls = []
        real = Canvas._draw_batch
        with patch.object(Canvas, "_draw_batch", lambda c, fb, rows: (calls.append(len(rows)), real(c, fb, rows))[1]), \
                patch.object(Canvas, "_probe_batch", lambda c: level):
            canvas._begin_draw()
            self.scene(canvas)
            canvas._end_draw()
        canvas.bars()
        return canvas.snapshot(), calls

    def test_batched_shapes_match_immediate_ones(self):
        for size in self.SIZES:
            want, none = self.frame(size, 0)
            got, calls = self.frame(size, 2)
            self.assertEqual((got, none, len(calls)), (want, [], 1), size)
            self.assertGreater(calls[0], 8)

    def test_sprites_only_pygraphics_draws_shapes_at_once(self):
        want, _ = self.frame(self.SIZES[1], 0)
        got, calls = self.frame(self.SIZES[1], 1)
        self.assertEqual((got, calls), (want, []))

    def test_a_repeated_line_reuses_its_record(self):
        canvas = gamekit.screen.canvas = Canvas(40, 30, 40, 40)
        with patch.object(Canvas, "_probe_batch", lambda c: 2):
            canvas._begin_draw()
            for color in ((255, 0, 0), (255, 0, 0), [255, 0, 0]):
                canvas.line(1, 2, 30, 20, color)
            rows = list(canvas._rows)
            canvas._end_draw()
        self.assertIs(rows[0], rows[1])
        self.assertEqual((rows[0], rows[0] is rows[2]), (rows[2], False))

    def test_moving_lines_do_not_pile_up(self):
        canvas = gamekit.screen.canvas = Canvas(40, 30, 40, 40)
        with patch.object(Canvas, "_probe_batch", lambda c: 2):
            for frame in range(50):
                canvas._begin_draw()
                for n in range(6):
                    canvas.line(frame, n, 30, 20 + n, "white")  # six lines, all new every frame
                canvas._end_draw()
                self.assertLessEqual(len(canvas._lines) + len(canvas._last_lines), 12)
            canvas._begin_draw()
            canvas.line(49, 0, 30, 20, "white")  # drawn last frame: its record comes back
            again = canvas._rows[0]
            canvas._end_draw()
            self.assertIs(again, canvas._lines[(49, 0, 30, 20, "white")])

    def test_a_still_scene_keeps_its_cache(self):
        canvas = gamekit.screen.canvas = Canvas(40, 30, 40, 40)
        with patch.object(Canvas, "_probe_batch", lambda c: 2):
            seen = []
            for frame in range(4):
                canvas._begin_draw()
                for n in range(6):
                    canvas.line(0, n, 30, 20 + n, "white")
                seen.append((canvas._lines, list(canvas._rows)))
                canvas._end_draw()
        self.assertEqual(len(canvas._lines), 6)
        self.assertEqual(len(canvas._last_lines), 0)
        for lines, rows in seen[1:]:
            self.assertIs(lines, seen[1][0])
            self.assertTrue(all(a is b for a, b in zip(rows, seen[1][1])))

    def test_shapes_wait_for_the_copy_of_the_picture_on_show(self):
        canvas = gamekit.screen.canvas = Canvas(16, 16)
        canvas.rebind(bytearray(16 * 16 * 2), sync_from=bytearray(b"\x1f\x00" * 256))
        with patch.object(Canvas, "_probe_batch", lambda c: 2):
            canvas._begin_draw()
            canvas.line(0, 0, 1, 1, "white")
            canvas._end_draw()
        self.assertEqual(canvas.get_pixel(9, 9), (0, 0, 248))


class WholePixelMoves(unittest.TestCase):
    def test_whole_pixel_moves_stay_integers(self):
        actor = gamekit.Actor(gamekit.Art("moves4", (6, 6), bitmap=Bitmap(6, 6, bytearray(72), None)), pos=(10, 10))
        actor.x += 1
        actor.y -= 2
        self.assertEqual(actor.pos, (11, 8))
        self.assertTrue(all(type(v) is int for v in (actor.x, actor.y, actor.rect.x, actor.rect.y)))
        actor.x += 0.5
        self.assertEqual(actor.x, 11.5)

    def test_a_full_screen_surface_keeps_its_scaled_copy(self):
        _variants.clear()
        with patch.object(_variants, "max_bytes", 4096):
            _surface_bitmap(Canvas(16, 16, 32, 32), gamekit.Surface((16, 16)))
        self.assertEqual(len(_variants.items), 1)


class SvgAngle(unittest.TestCase):
    """``svgio.open(source, scale=, angle=)`` where it exists, and a wrapper drawing where it doesn't."""

    SVG = b'<svg xmlns="http://www.w3.org/2000/svg" width="8" height="4"><rect width="8" height="4" fill="#00f"/></svg>'

    def setUp(self):
        if gamekit.art.svgio is None:
            self.skipTest("no svgio")
        self.art = gamekit.Art("bar", (8, 4), svg=self.SVG)

    def decoder_class(self, takes_angle, seen):
        """A stand-in ``SvgDecoder`` that records what it was asked and reports a turned box."""

        class Fake:
            def open(fake, source, scale=None, angle=None, **kwargs):
                if angle is not None and not takes_angle:
                    raise TypeError("open() got an unexpected keyword argument 'angle'")
                seen.append({"scale": scale, "angle": angle, "wrapped": b"rotate(" in bytes(source)})
                return (4, 8) if (angle or b"rotate(" in bytes(source)) else (8, 4)

            def decode(fake, pix, alpha=None):
                pix[:] = b"\x1f\x00" * (len(pix) // 2)
                if alpha is not None:
                    alpha[:] = b"\xff" * len(alpha)

            def close(fake):
                pass

        return Fake

    def with_decoder(self, takes_angle):
        seen = []
        real = gamekit.art.svgio.SvgDecoder
        gamekit.art.svgio.SvgDecoder = self.decoder_class(takes_angle, seen)
        gamekit.art._svg_angle = None
        try:
            bm = self.art.bitmap(1, 90)
        finally:
            gamekit.art.svgio.SvgDecoder = real
            gamekit.art._svg_angle = None
        return bm, seen

    def test_angle_goes_to_svgio_when_it_takes_one(self):
        bm, seen = self.with_decoder(True)
        self.assertEqual((bm.w, bm.h), (4, 8))
        self.assertEqual(seen[-1], {"scale": 1, "angle": 90, "wrapped": False})

    def test_an_svgio_without_angle_gets_a_turned_wrapper_instead(self):
        bm, seen = self.with_decoder(False)
        self.assertEqual((bm.w, bm.h), (4, 8))
        self.assertEqual(seen[-1], {"scale": 1, "angle": None, "wrapped": True})

    def test_actor_width_is_passed_to_the_svg_decoder_as_scale(self):
        seen = []
        gamekit.screen.canvas = Canvas(80, 60)
        actor = gamekit.Actor(self.art, width=64)
        with patch.object(gamekit.art.svgio, "SvgDecoder", self.decoder_class(True, seen)):
            actor.draw()
        self.assertEqual(seen, [{"scale": 8, "angle": None, "wrapped": False}])

    def test_unturned_svg_never_asks_for_an_angle(self):
        seen = []
        real = gamekit.art.svgio.SvgDecoder
        gamekit.art.svgio.SvgDecoder = self.decoder_class(True, seen)
        try:
            bm = self.art.bitmap(1, 0)
        finally:
            gamekit.art.svgio.SvgDecoder = real
        self.assertEqual((bm.w, bm.h), (8, 4))
        self.assertEqual(seen[-1]["angle"], None)

    def test_the_real_svgio_turns_a_quarter_either_way(self):
        gamekit.art._svg_angle = None
        bm = self.art.bitmap(1, 90)
        self.assertEqual((bm.w, bm.h), (4, 8))


def palette_png(width, height, depth, indexes, palette, trns=None):
    """A palette PNG: ``indexes`` is a list of rows of palette numbers; ``trns`` is the alpha table."""
    raw = b""
    for row in indexes:
        bits = "".join(format(i, f"0{depth}b") for i in row)
        bits += "0" * (-len(bits) % 8)
        raw += b"\x00" + bytes(int(bits[n:n + 8], 2) for n in range(0, len(bits), 8))

    def chunk(tag, data):
        body = tag + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    out = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, depth, 3, 0, 0, 0))
    out += chunk(b"PLTE", b"".join(bytes(c) for c in palette))
    if trns is not None:
        out += chunk(b"tRNS", bytes(trns))
    return out + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def rgb_key_png(width, height, rows, key):
    """An RGB PNG with a ``tRNS`` colour key."""
    raw = b"".join(b"\x00" + b"".join(bytes(p) for p in row) for row in rows)

    def chunk(tag, data):
        body = tag + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    out = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
    out += chunk(b"tRNS", struct.pack(">HHH", *key))
    return out + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def filtered_png(width, height, kind, rows, first):
    """An 8-bit RGBA (``kind`` 6) or grey-alpha (4) PNG whose row ``y`` uses filter ``(first + y) % 5``."""
    step = {4: 2, 6: 4}[kind]
    raw = bytearray()
    above = bytes(width * step)
    for y, row in enumerate(rows):
        filt = (first + y) % 5
        raw.append(filt)
        for i, value in enumerate(row):
            a = row[i - step] if i >= step else 0
            b = above[i]
            c = above[i - step] if i >= step else 0
            p = a + b - c
            paeth = min((a, b, c), key=lambda v: abs(p - v))
            raw.append((value - (0, a, b, (a + b) // 2, paeth)[filt]) & 255)
        above = row

    def chunk(tag, data):
        body = tag + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    out = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, kind, 0, 0, 0))
    return out + chunk(b"IDAT", zlib.compress(bytes(raw))) + chunk(b"IEND", b"")


def grey_key_png(depth):
    """Two grey pixels, the first of them the file's transparent colour."""
    key = ((1 << depth) - 1) // 3
    size = (2 * depth + 7) // 8
    row = ((key << depth | key + 1) << (size * 8 - 2 * depth)).to_bytes(size, "big")

    def chunk(tag, data):
        body = tag + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    out = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 1, depth, 0, 0, 0, 0))
    return out + chunk(b"tRNS", struct.pack(">H", key)) + chunk(b"IDAT", zlib.compress(b"\x00" + row)) + chunk(b"IEND", b"")


def nearest_pixel(buf, w, h, new_w, new_h, bytes_per_pixel):
    """What ``pygraphics.scale_buffer`` returns, a pixel at a time."""
    out = bytearray()
    for y in range(new_h):
        for x in range(new_w):
            at = (y * h // new_h * w + x * w // new_w) * bytes_per_pixel
            out += buf[at:at + bytes_per_pixel]
    return out


def alpha_cases():
    """``(png, width, height, alpha)`` for both kinds, with each filter taking a turn on the first row."""
    import random

    rng = random.Random(7)
    width, height = 13, 11
    cases = []
    for kind, step in ((6, 4), (4, 2)):
        for first in range(5):
            # Many repeats of 0 and 255, so Paeth meets ties and flat runs as well as noise.
            rows = [bytes(rng.choice((0, 0, 255, 255, rng.randrange(256))) for _ in range(width * step)) for _ in range(height)]
            alpha = b"".join(bytes(row[x * step + step - 1] for x in range(width)) for row in rows)
            cases.append((filtered_png(width, height, kind, rows, first), width, height, alpha))
    return cases


class PortableCode(unittest.TestCase):
    """What MicroPython and CircuitPython can't do stays out of both packages."""

    def sources(self):
        root = Path(_env.ROOT) / "packages"
        return [p for part in ("gamekit", "gamekit-compat") for p in sorted((root / part).rglob("*.py"))]

    def test_no_slice_has_a_step(self):
        import ast

        found = []
        for path in self.sources():
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.Slice) and node.step is not None:
                    found.append(f"{path.name}:{node.lineno}")
        self.assertEqual(found, [])

    def test_no_name_the_boards_lack(self):
        text = {p.name: p.read_text() for p in self.sources()}
        for needle in ("FileNotFoundError", "frombytes", "metaclass="):
            hits = [name for name, body in text.items() if needle in body and name != "enum.py"]
            self.assertEqual(hits, [], needle)

    def test_a_missing_font_is_an_oserror(self):
        from gamekit import text

        with self.assertRaises(OSError):
            text.get_font(".", "no_such_font", 12)


class AlphaPng(unittest.TestCase):
    def test_palette_pngs_keep_their_transparency_at_every_depth(self):
        for depth, count in ((1, 2), (2, 4), (4, 16), (8, 16)):
            palette = [(i * 10, 200, 0) for i in range(count)]
            trns = [0 if i == 0 else 255 for i in range(count)]
            rows = [[(x + y) % count for x in range(5)] for y in range(3)]
            bm = gamekit.art.load_png(palette_png(5, 3, depth, rows, palette, trns))
            for y in range(3):
                for x in range(5):
                    want = 0 if rows[y][x] == 0 else 255
                    self.assertEqual(bm.alpha[y * 5 + x], want, (depth, x, y))

    def test_a_palette_png_without_a_trns_chunk_is_opaque(self):
        bm = gamekit.art.load_png(palette_png(2, 2, 8, [[0, 1], [1, 0]], [(1, 2, 3), (4, 5, 6)]))
        self.assertTrue(bm.alpha is None or set(bm.alpha) == {255})

    def test_fully_opaque_alpha_is_elided_after_decoding_and_scaling(self):
        solid = (200, 0, 0, 255)
        pngs = (png_bytes(2, 2, [[solid] * 2] * 2), adam7_png(2, 2, lambda x, y: solid))
        for data in pngs:
            self.assertIsNone(gamekit.art.load_png(data).alpha)
        bm = gamekit.Bitmap(2, 2, b"\x1f\x00" * 4, bytes([255, 0, 0, 0]))
        self.assertIsNone(bm.scaled(1, 1).alpha)
        self.assertEqual(bm.scaled(2, 4).alpha, bytes([255, 0, 255, 0, 0, 0, 0, 0]))

    def test_an_rgb_png_colour_key_is_transparent(self):
        rows = [[(10, 20, 30), (200, 0, 0)], [(200, 0, 0), (10, 20, 30)]]
        bm = gamekit.art.load_png(rgb_key_png(2, 2, rows, (10, 20, 30)))
        self.assertEqual(list(bm.alpha), [0, 255, 255, 0])

    def test_the_desktop_reader_and_the_portable_one_agree(self):
        art = gamekit.art
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow reads the alpha on a desktop")
        import io
        import random

        rng = random.Random(7)
        width, height = 37, 23
        noise = bytes(rng.randrange(256) for _ in range(width * height * 4))
        pictures = []
        for mode in ("RGBA", "LA"):
            im = Image.frombytes(mode, (width, height), noise[:width * height * len(mode)])
            pictures.append((mode, im, {}))
        # A smooth gradient makes the encoder choose Sub, Up, Average and Paeth rows.
        ramp = Image.new("RGBA", (width, height))
        ramp.putdata([(x * 6, y * 10, (x * y) & 255, (x * 5 + y * 3) & 255) for y in range(height) for x in range(width)])
        pictures.append(("RGBA ramp", ramp, {"optimize": True}))
        indexed = Image.frombytes("P", (width, height), bytes(rng.randrange(16) for _ in range(width * height)))
        indexed.putpalette([c for i in range(16) for c in (i * 15, 255 - i * 15, 40)])
        pictures.append(("P", indexed, {"transparency": bytes(rng.randrange(256) for _ in range(16))}))
        for name, im, options in pictures:
            out = io.BytesIO()
            im.save(out, "PNG", **options)
            data = out.getvalue()
            with self.subTest(name):
                fast = art.png_alpha(data, width, height)
                saved, art._Image = art._Image, None
                try:
                    portable = art.png_alpha(data, width, height)
                finally:
                    art._Image = saved
                self.assertEqual(bytes(fast), bytes(portable))
                self.assertGreater(len(set(portable)), 1)

    def test_8_bit_alpha_is_read_without_unfiltering_colour(self):
        art = gamekit.art
        with patch.object(art, "_Image", None), \
                patch.object(art, "_unfilter_rows", side_effect=AssertionError("unfiltered the colour too")):
            for case, (data, width, height, alpha) in enumerate(alpha_cases()):
                with self.subTest(case):
                    self.assertEqual(bytes(art.png_alpha(data, width, height)), alpha)

    def test_a_pngio_that_reads_alpha_gives_the_same_bitmaps(self):
        art = gamekit.art
        self.assertEqual(Path(art.pngio.__file__), ROOT / "utils" / "pngio.py")
        self.assertTrue(art._DECODES_ALPHA)
        rows = [[0, 1], [1, 0]]
        pictures = [data for data, _w, _h, _alpha in alpha_cases()]
        pictures += [palette_png(2, 2, depth, rows, [(1, 2, 3), (4, 5, 6)], trns)
                     for depth in (1, 2, 4, 8) for trns in (None, [0, 200])]
        pictures.append(rgb_key_png(2, 2, [[(10, 20, 30), (200, 0, 0)]] * 2, (10, 20, 30)))
        pictures.append(png_bytes(2, 2, [[(200, 0, 0, 255)] * 2] * 2))  # opaque: no plane is kept
        # A grey colour key is a raw sample, at every depth.
        pictures += [grey_key_png(depth) for depth in (1, 2, 4, 8)]
        for case, data in enumerate(pictures):
            with self.subTest(case):
                with patch.object(art, "png_alpha", side_effect=AssertionError("read the file twice")):
                    new = art.load_png(data)
                with patch.object(art, "_DECODES_ALPHA", False):
                    old = art.load_png(data)
                self.assertEqual((new.pix, new.alpha), (old.pix, old.alpha))
        # 16 bits a channel stays with the reader that matches the whole key.
        deep = grey_key_png(16)
        self.assertEqual(list(art.load_png(deep).alpha), [0, 255])

    def test_scaling_is_the_same_when_pygraphics_resizes(self):
        import random

        canvas = gamekit.canvas
        rng = random.Random(7)
        resize = getattr(pygraphics, "scale_buffer", None) or nearest_pixel
        calls = []

        def spy(buf, w, h, new_w, new_h, bytes_per_pixel):
            calls.append(bytes_per_pixel)
            return resize(buf, w, h, new_w, new_h, bytes_per_pixel)

        for plane in (True, False):
            pix = bytearray(rng.randrange(256) for _ in range(13 * 9 * 2))
            alpha = bytearray(rng.choice((0, 255)) for _ in range(13 * 9)) if plane else None
            bm = Bitmap(13, 9, pix, alpha)
            for size in ((1, 1), (5, 4), (13, 8), (40, 27), (12.7, 30.2)):
                with self.subTest(plane=plane, size=size):
                    with patch.object(canvas, "_scale_buffer", None):
                        want = bm.scaled(*size)
                    del calls[:]
                    with patch.object(canvas, "_scale_buffer", spy):
                        got = bm.scaled(*size)
                    self.assertEqual((got.w, got.h, got.pix, got.alpha), (want.w, want.h, want.pix, want.alpha))
                    self.assertEqual(calls, [2, 1] if plane else [2])

    def test_a_32_bit_bmp_with_all_zero_alpha_is_opaque(self):
        bm = gamekit.art.load_bmp(bmp_bytes(3, 3, 32, lambda x, y: (200, 10, 10, 0)))
        self.assertTrue(bm.alpha is None or set(bm.alpha) == {255})
        bm = gamekit.art.load_bmp(bmp_bytes(3, 3, 32, lambda x, y: (200, 10, 10, 255 if x else 0)))
        self.assertEqual(bm.alpha[0], 0)
        self.assertEqual(bm.alpha[1], 255)


class FakeVoice:
    def __init__(self):
        self.sample = None
        self.loop = False
        self.playing = False
        self.level = 1.0
        self.starts = 0

    def play(self, sample, loop=False):
        self.sample, self.loop, self.playing = sample, loop, True
        self.starts += 1

    def stop(self):
        self.playing = False


class FakeMixer:
    def __init__(self):
        self.voice = [FakeVoice() for _ in range(8)]


class SoundControl(unittest.TestCase):
    def setUp(self):
        from gamekit import audio

        self.audio = audio
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = make_game_dir(self.tmp.name)
        gamekit.sounds.set_base(str(self.dir))
        gamekit.music.set_base(str(self.dir))
        self.saved = (audio.engine.mixer, audio.engine._tried, audio.engine._owner, audio.engine._again,
                      audio._sample_from_pcm)
        audio.engine.mixer = FakeMixer()
        audio.engine._owner = [0] * audio.VOICES
        audio.engine._again = {}
        audio._sample_from_pcm = lambda pcm: pcm
        gamekit.music.stop()

    def tearDown(self):
        gamekit.music.stop()
        a = self.audio
        a.engine.mixer, a.engine._tried, a.engine._owner, a.engine._again, a._sample_from_pcm = self.saved
        self.tmp.cleanup()

    def test_stopping_one_sound_leaves_another_playing(self):
        a, b = gamekit.sounds.beep, self.audio.Sound("other", pcm=bytearray(8))
        a.play()
        b.play()
        a.stop()
        playing = [v.playing for v in self.audio.engine.mixer.voice]
        self.assertEqual(playing.count(True), 1)
        self.assertTrue(self.audio.engine.mixer.voice[b._voice[0]].playing)

    def test_a_stale_stop_does_not_silence_the_voice_s_new_owner(self):
        a = self.audio.Sound("a", pcm=bytearray(8))
        a.play()
        old = a._voice
        # Fill every voice so the next sound is handed a voice that is still busy.
        others = [self.audio.Sound(f"o{i}", pcm=bytearray(8)) for i in range(8)]
        for s in others:
            s.play()
        a.stop()  # a's voice was taken over; this must not stop whoever has it now
        self.audio.engine.stop(old)
        self.assertGreaterEqual([v.playing for v in self.audio.engine.mixer.voice].count(True), 7)

    def test_loops_counts(self):
        one = len(gamekit.sounds.beep._wav())
        for loops, times in ((0, 1), (1, 2), (2, 3)):
            gamekit.sounds.beep.play(loops)
            voice = self.audio.engine.mixer.voice[gamekit.sounds.beep._voice[0]]
            self.assertEqual(len(voice.sample), one * times, loops)
            self.assertFalse(voice.loop)
            gamekit.sounds.beep.stop()
        gamekit.sounds.beep.play(-1)
        voice = self.audio.engine.mixer.voice[gamekit.sounds.beep._voice[0]]
        self.assertTrue(voice.loop)
        self.assertEqual(len(voice.sample), one)

    def test_a_compressed_sound_is_started_again_for_each_loop(self):
        a = self.audio
        made = []
        with patch.object(a, "open_stream", side_effect=lambda path: made.append(path) or bytearray(8)):
            s = a.Sound("tune", path="x/tune.ogg")
            s.play(2)
            index = s._voice[0]
            voice = a.engine.mixer.voice[index]
            for _ in range(5):
                voice.playing = False
                a.engine.service()
        self.assertEqual(len(made), 3)  # the first play and two more

    def test_pcm_for_mixer_converts_every_layout_without_slices_or_frombytes(self):
        a = self.audio
        out = a.pcm_for_mixer(44100, 1, 16, struct.pack("<4h", 1000, -1000, 2000, -2000))
        self.assertEqual(list(out), [1000, 1000, -1000, -1000, 2000, 2000, -2000, -2000])
        out = a.pcm_for_mixer(44100, 2, 16, struct.pack("<4h", 1, 2, 3, 4))
        self.assertEqual(list(out), [1, 2, 3, 4])
        out = list(a.pcm_for_mixer(44100, 1, 8, bytes([128, 255])))
        self.assertEqual(out[0], out[1])
        self.assertEqual(out[0], 0)
        self.assertGreater(out[2], 30000)
        out = a.pcm_for_mixer(22050, 1, 16, struct.pack("<2h", 500, 500))
        self.assertEqual(len(out), 8)

    def test_music_pause_really_stops_the_voice_and_resumes_from_the_same_place(self):
        (self.dir / "music").mkdir()
        write_wav(self.dir / "music" / "theme.wav", ms=1000)
        voice = self.audio.engine.mixer.voice[self.audio.MUSIC_VOICE]
        gamekit.music.play("theme")
        self.assertTrue(voice.playing)
        full = len(voice.sample)
        gamekit.music.tick(0.25)
        gamekit.music.pause()
        self.assertFalse(voice.playing)
        gamekit.music.tick(5.0)  # time does not pass while paused
        gamekit.music.unpause()
        self.assertTrue(voice.playing)
        self.assertAlmostEqual(len(voice.sample) / full, 0.75, places=2)

    def test_fadeout_while_paused_stops_and_does_not_unmute(self):
        (self.dir / "music").mkdir()
        write_wav(self.dir / "music" / "theme.wav", ms=500)
        voice = self.audio.engine.mixer.voice[self.audio.MUSIC_VOICE]
        gamekit.music.play("theme")
        gamekit.music.pause()
        gamekit.music.fadeout(0.5)
        gamekit.music.tick(0.1)
        self.assertFalse(voice.playing)
        self.assertFalse(gamekit.music.is_playing())


class RunnerFixes(unittest.TestCase):
    def test_script_paths_split_on_either_slash(self):
        from gamekit import runner

        self.assertEqual(runner._folder_of("a/b/game.py"), "a/b")
        self.assertEqual(runner._folder_of("C:\\games\\z\\game.py"), "C:\\games\\z")
        self.assertEqual(runner._folder_of("game.py"), ".")
        self.assertEqual(runner._folder_of("/game.py"), "/")

    def test_desktop_pygame_imports_are_scoped_to_the_game(self):
        def pygame_modules():
            return {name: module for name, module in sys.modules.items()
                    if name == "pygame" or name.startswith("pygame.")}

        original = pygame_modules()
        fake = {
            "pygame": type(sys)("pygame"),
            "pygame.transform": type(sys)("pygame.transform"),
            "pygame.unavailable": None,
        }
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "game.py"
            script.write_text(
                "import pgzrun\n"
                "import pygame\n"
                "from pygame.transform import flip\n"
                "WIDTH = HEIGHT = 8\n"
                "sprite = pygame.Surface((2, 2))\n"
                "def draw():\n"
                "    screen.surface.blit(flip(sprite, True, False), (0, 0))\n"
                "pgzrun.go()\n"
            )
            try:
                for before in ({}, fake):
                    with self.subTest(pygame_present=bool(before)):
                        for name in pygame_modules():
                            del sys.modules[name]
                        sys.modules.update(before)
                        display = FakeDisplay(8, 8)
                        game = gamekit.run(str(script), display=display, frames=3)
                        self.assertEqual(display.shows, 3)
                        self.assertEqual(game.ns["pygame"].__version__, "2.0.0-gamekit")
                        self.assertEqual(pygame_modules(), before)
            finally:
                for name in pygame_modules():
                    del sys.modules[name]
                sys.modules.update(original)

    def test_scaling_onto_the_screen_fills_it_at_the_screens_scale(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "game.py"
            script.write_text(
                "import pgzrun\n"
                "from pygame import Surface, transform\n"
                "WIDTH = HEIGHT = 20\n"
                "grid = Surface((2, 2))\n"
                "grid.set_at((0, 0), (255, 255, 255))\n"
                "def draw():\n"
                "    transform.scale(grid, (WIDTH, HEIGHT), screen.surface)\n"
                "pgzrun.go()\n"
            )
            probe = Canvas._probe_blend
            for native in (True, False):
                with self.subTest(pygraphics_scales=native):
                    display = FakeDisplay(20, 10)
                    with patch.object(Canvas, "_probe_blend", lambda self, native=native: native and probe(self)):
                        gamekit.run(str(script), display=display, frames=2)
                    # The panel shows the 20 by 20 canvas at half size, 10 by 10, with bars either side.
                    self.assertEqual([pixel(display.frame, 20, x, y) for x, y in ((6, 2), (8, 3), (6, 7), (12, 2), (12, 7))],
                                     [0xFFFF, 0xFFFF, 0, 0, 0])

    def test_storage_path_resets_for_each_game(self):
        for name in ("one.py", "two.py"):
            game = gamekit.run({"WIDTH": 8, "HEIGHT": 8, "__file__": name}, display=FakeDisplay(8, 8), start_loop=False)
            self.assertNotIn("score", gamekit.storage)
            self.assertNotEqual(gamekit.storage.path, "/stale/path")
            gamekit.storage["score"] = 1
            gamekit.storage.path = "/stale/path"
            del game

    def test_gamekit_compat_is_kept_while_third_party_pgzrun_is_shadowed(self):
        from gamekit import runner

        ours = type(sys)("pgzrun")
        ours._GAMEKIT_COMPAT = True
        sys.modules["pgzrun"] = ours
        try:
            saved = runner._install_pgz_modules(lambda: None)
        finally:
            del sys.modules["pgzrun"]
            for name, prev in saved:
                if prev is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = prev
        self.assertNotIn("pgzrun", [name for name, _ in saved])

        # A real Pygame Zero installed on desktop must NOT hijack gamekit.run("game.py").
        called = []
        third_party = type(sys)("pgzrun")
        third_party.go = lambda: called.append("third-party")
        sys.modules["pgzrun"] = third_party
        try:
            with tempfile.TemporaryDirectory() as tmp:
                script = Path(tmp) / "g.py"
                script.write_text("import pgzrun\nWIDTH = 8\nHEIGHT = 8\ndrawn = 0\ndef draw():\n    global drawn\n    drawn += 1\npgzrun.go()\n")
                game = gamekit.run(str(script), display=FakeDisplay(8, 8), frames=2)
                self.assertEqual(game.ns["drawn"], 2)
                self.assertEqual(called, [])
            self.assertIs(sys.modules.get("pgzrun"), third_party)
        finally:
            sys.modules.pop("pgzrun", None)

        # A real Pygame Zero on sys.path (not yet imported) must never be imported or crash gamekit.run.
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "pgzrun.py").write_text(
                "raise ImportError(\"You are running from an interactive interpreter. 'import pgzrun' only works when you are running a Python file.\")\n"
            )
            script = Path(tmp) / "g2.py"
            script.write_text("import pgzrun\nWIDTH = 8\nHEIGHT = 8\ndrawn = 0\ndef draw():\n    global drawn\n    drawn += 1\npgzrun.go()\n")
            sys.modules.pop("pgzrun", None)
            sys.path.insert(0, tmp)
            try:
                game = gamekit.run(str(script), display=FakeDisplay(8, 8), frames=2)
                self.assertEqual(game.ns["drawn"], 2)
                self.assertNotIn("pgzrun", sys.modules)
            finally:
                sys.path.remove(tmp)
                sys.modules.pop("pgzrun", None)

    def test_a_missing_module_gets_a_stand_in_that_is_taken_out_again(self):
        from gamekit import runner

        for name in ("pgzrun", "pgzero"):
            sys.modules.pop(name, None)
        real_ours = runner._ours
        runner._ours = lambda name: False
        try:
            saved = runner._install_pgz_modules(lambda: "go")
        finally:
            runner._ours = real_ours
        try:
            self.assertEqual(sorted(name for name, _ in saved), ["pgzero", "pgzrun"])
            self.assertEqual(sys.modules["pgzrun"].go(), "go")
        finally:
            for name, prev in saved:
                if prev is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = prev

    def test_direct_go_keeps_top_level_storage_and_timers(self):
        from gamekit import runner

        import __main__

        ticks = []
        now = [0]

        def fake_ticks():
            now[0] += 20
            return now[0]

        gamekit.clock.clear()
        gamekit.storage.clear()
        gamekit.storage.path = None
        gamekit.storage.setdefault("best", 7)
        gamekit.clock.schedule_interval(lambda: ticks.append(1), 0.01)
        old_open = runner._open_display
        old_ticks = runner._ticks_ms
        old_sleep = runner._sleep_ms
        saved_attrs = {k: getattr(__main__, k) for k in ("WIDTH", "HEIGHT", "draw", "update") if hasattr(__main__, k)}
        runner._open_display = lambda w, h, title: (FakeDisplay(w, h), False)
        runner._ticks_ms = fake_ticks
        runner._sleep_ms = lambda ms: None
        try:
            __main__.WIDTH = 8
            __main__.HEIGHT = 8
            __main__.draw = lambda: None
            count = [0]

            def _upd(dt):
                count[0] += 1
                if count[0] >= 5:
                    gamekit.exit()

            __main__.update = _upd
            gamekit.go()
            self.assertEqual(gamekit.storage.get("best"), 7)
            self.assertGreaterEqual(len(ticks), 1)
        finally:
            runner._open_display = old_open
            runner._ticks_ms = old_ticks
            runner._sleep_ms = old_sleep
            for k in ("WIDTH", "HEIGHT", "draw", "update"):
                if k in saved_attrs:
                    setattr(__main__, k, saved_attrs[k])
                elif hasattr(__main__, k):
                    delattr(__main__, k)

    def test_a_board_config_that_fails_inside_is_not_hidden(self):
        from gamekit import runner

        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "board_config.py").write_text("import module_that_is_not_there\n")
            sys.path.insert(0, tmp)
            sys.modules.pop("board_config", None)
            try:
                with self.assertRaises(ImportError) as caught:
                    runner._open_display(8, 8, "t")
            finally:
                sys.path.remove(tmp)
                sys.modules.pop("board_config", None)
        self.assertIn("module_that_is_not_there", str(caught.exception))

    def test_actor_anchor_can_be_read_and_changed(self):
        gamekit.screen.canvas = Canvas(40, 40)
        with tempfile.TemporaryDirectory() as tmp:
            gamekit.images.set_base(str(make_game_dir(tmp)))
            actor = gamekit.Actor("block", pos=(20, 20))
            self.assertEqual(actor.anchor, ("center", "center"))
            actor.anchor = ("left", "top")
            self.assertEqual(actor.anchor, ("left", "top"))
            self.assertEqual(actor.pos, (20, 20))
            self.assertEqual(actor.topleft, (20, 20))
            with self.assertRaises(ValueError):
                actor.anchor = ("nowhere", "top")

    def test_key_hooks_get_the_modifier_keys(self):
        seen = []
        ns = {"WIDTH": 8, "HEIGHT": 8, "on_key_down": lambda key, mod: seen.append(mod)}
        game = gamekit.run(ns, display=FakeDisplay(8, 8), start_loop=False)
        game.handle_event(ev.Key(ev.KEYDOWN, "a", 97, gamekit.keymods.SHIFT, 4, None))
        self.assertEqual(seen, [gamekit.keymods.SHIFT])
        self.assertTrue(hasattr(gamekit.keymods, "SHIFT"))
        self.assertTrue(hasattr(gamekit.keymods, "CTRL"))
        self.assertIs(ns["keymods"], gamekit.keymods)


class FakeTimer:
    """Stands in for the host's periodic timer: the test fires it by hand."""

    def __init__(self, period, callback):
        self.period = period
        self.callback = callback
        self.alive = True

    def deinit(self):
        self.alive = False

    def fire(self):
        self.callback(self)


class BrowserLoop(unittest.TestCase):
    """In a browser page ``mainloop`` hands its frames to the host's timer instead of blocking."""

    def setUp(self):
        from gamekit import runner

        self.runner = runner
        self.timers = []
        self._browser = runner._browser
        self._schedule = runner._schedule
        runner._browser = lambda: True
        runner._schedule = self._make_timer
        self.addCleanup(self._restore)

    def _restore(self):
        self.runner._browser = self._browser
        self.runner._schedule = self._schedule

    def _make_timer(self, period, callback):
        timer = FakeTimer(period, callback)
        self.timers.append(timer)
        return timer

    def test_mainloop_returns_at_once_and_frames_come_from_the_timer(self):
        calls = []
        ns = {"WIDTH": 8, "HEIGHT": 8, "update": lambda dt: calls.append(dt), "draw": lambda: None}
        display = FakeDisplay(8, 8)
        game = gamekit.run(ns, display=display, fps=50)
        self.assertTrue(game.running)
        self.assertEqual(game.frames, 0)
        self.assertEqual(len(self.timers), 1)
        self.assertEqual(self.timers[0].period, 20)
        for _ in range(3):
            self.timers[0].fire()
        self.assertEqual(game.frames, 3)
        self.assertEqual(len(calls), 3)
        self.assertEqual(display.shows, 3)
        game.close()
        self.assertFalse(self.timers[0].alive)

    def test_a_second_mainloop_call_does_not_start_a_second_timer(self):
        game = gamekit.run({"WIDTH": 8, "HEIGHT": 8}, display=FakeDisplay(8, 8))
        game.mainloop()
        self.assertEqual(len(self.timers), 1)
        self.timers[0].fire()
        game.close()

    def test_the_frame_limit_stops_the_timer_and_gives_the_names_back(self):
        import builtins

        ns = {"WIDTH": 8, "HEIGHT": 8}
        game = gamekit.run(ns, display=FakeDisplay(8, 8), frames=2)
        self.assertTrue(hasattr(builtins, "Actor"), "the names stay shared while the game runs")
        self.timers[0].fire()
        self.assertTrue(self.timers[0].alive)
        self.timers[0].fire()
        self.assertFalse(self.timers[0].alive)
        self.assertFalse(game.running)
        self.assertEqual(game.frames, 2)
        self.assertFalse(hasattr(builtins, "Actor"))
        self.timers[0].fire()
        self.assertEqual(game.frames, 2)

    def test_waiting_on_the_card_leaves_the_browser_frame_limit_for_play(self):
        key = ev.Key(ev.KEYDOWN, "space", gamekit.keys.SPACE, 0, 0, None)
        batches = iter(([], [], [key]))
        display = FakeDisplay()
        game = gamekit.run({"CONTROLS": []}, display=display,
                           events=lambda: next(batches, None), frames=2)
        timer = self.timers[0]
        self.addCleanup(game.close)
        for _ in range(3):
            timer.fire()
        self.assertEqual(game.frames, 0)
        self.assertEqual(display.shows, 1)
        self.assertTrue(timer.alive)
        timer.fire()
        timer.fire()
        self.assertEqual(game.frames, 2)
        self.assertEqual(display.shows, 3)
        self.assertFalse(timer.alive)

    def test_input_events_reach_the_hooks_on_the_next_frame(self):
        seen = []
        queue = [[ev.Key(ev.KEYDOWN, "a", 97, 0, 4, None)], []]
        ns = {"WIDTH": 8, "HEIGHT": 8, "on_key_down": lambda key: seen.append(key)}
        game = gamekit.run(ns, display=FakeDisplay(8, 8), events=lambda: queue.pop(0) if queue else None)
        self.assertEqual(seen, [])
        self.timers[0].fire()
        self.assertEqual(seen, [97])
        game.close()

    def test_exit_and_quit_events_end_the_game_cleanly(self):
        ns = {"WIDTH": 8, "HEIGHT": 8, "update": lambda dt: gamekit.runner.exit()}
        game = gamekit.run(ns, display=FakeDisplay(8, 8))
        self.timers[0].fire()
        self.assertFalse(game.running)
        self.assertFalse(self.timers[0].alive)
        queue = [[ev.Quit(ev.QUIT)]]
        game = gamekit.run({"WIDTH": 8, "HEIGHT": 8}, display=FakeDisplay(8, 8), events=lambda: queue.pop(0))
        self.timers[1].fire()
        self.assertFalse(game.running)
        self.assertFalse(self.timers[1].alive)

    def test_a_hook_that_raises_stops_the_timer_and_the_error_surfaces(self):
        def update(dt):
            raise ValueError("boom")

        game = gamekit.run({"WIDTH": 8, "HEIGHT": 8, "update": update}, display=FakeDisplay(8, 8))
        with self.assertRaises(ValueError):
            self.timers[0].fire()
        self.assertFalse(self.timers[0].alive)
        self.assertFalse(game.running)

    def test_the_blocking_loop_is_unchanged_off_the_browser(self):
        self.runner._browser = self._browser
        game = gamekit.run({"WIDTH": 8, "HEIGHT": 8}, display=FakeDisplay(8, 8), frames=3, fps=1000)
        self.assertEqual(game.frames, 3)
        self.assertEqual(self.timers, [])


MP_GAME = """
import pgzrun
from enum import Enum, finish


@finish
class Mode(Enum):
    MENU = 1
    PLAY = 2


WIDTH = 160
HEIGHT = 120
state = {"ticks": 0, "keys": 0, "t": 0.0, "mode": Mode.MENU}
ship = Actor("ghost", pos=(100, 80))
box = Rect(10, 10, 40, 20)


def tick():
    state["ticks"] += 1


clock.schedule_interval(tick, 0.25)


def on_key_down(key):
    state["keys"] += 1
    state["mode"] = Mode(2)
    sounds.beep.play()


def update(dt):
    state["t"] += dt


def draw():
    screen.fill("navy")
    screen.draw.filled_rect(box, "red")
    ship.draw()
    screen.draw.text("Hi %d" % state["ticks"], topleft=(10, 50), fontsize=16, color="white")


pgzrun.go()
"""

MP_DRIVER = """
import gamekit
import inputevents as ev


class Disp:
    width = 160
    height = 120
    frame = None

    def blit_rect(self, buf, x, y, w, h):
        self.frame = bytes(buf)


d = Disp()
g = gamekit.run("game.py", display=d, start_loop=False, base=".")
g.step()
first = d.frame
g.handle_event(ev.Key(ev.KEYDOWN, "space", gamekit.keys.SPACE, 0, 0, None))
for _ in range(90):
    g.step()
white = sum(1 for i in range(0, len(first), 2) if first[i] == 255 and first[i + 1] == 255)
alpha = gamekit.images.ghost.bitmap(1, 0).alpha
mode = g.ns["state"]["mode"]
print("RESULT", len(first), len(set(first)) > 3, d.frame != first, g.ns["state"]["ticks"], g.ns["state"]["keys"], white)
print("EXTRA", alpha[0], alpha[1], int(gamekit.sounds.beep.get_length() * 1000), mode.name, mode.value, mode is g.ns["Mode"].PLAY)
"""

MP_EARLY = """
import pgzrun

box = Rect(1, 2, 3, 4)
print("EARLY", box.w, type(screen).__name__, type(keyboard).__name__, type(clock).__name__, type(keymods).__name__)
"""

MP_DIRECT_GO = """
import pgzrun
from gamekit import runner


class Disp:
    width = 32
    height = 24
    shown = 0

    def blit_rect(self, buf, x, y, w, h):
        self.shown += 1


disp = Disp()
runner._open_display = lambda w, h, title: (disp, False)

WIDTH = 32
HEIGHT = 24
storage.setdefault("best", 7)
ticks = [0]
frames = [0]


def tick():
    ticks[0] += 1


clock.schedule_interval(tick, 0.01)


def update(dt):
    frames[0] += 1
    if frames[0] >= 4:
        exit()


def draw():
    screen.fill("blue")


pgzrun.go()
print("DIRECT", disp.shown, storage.get("best"), ticks[0])
"""


class EnumSource(unittest.TestCase):
    """``_enum_source`` decorates top-level Enum classes with the member order the script wrote."""

    def run_it(self, source):
        from gamekit import runner

        stub = type("Enum", (), {"_iterable": staticmethod(lambda names: names)})
        ns = {}
        with patch.dict(sys.modules, {"enum": stub}):
            return runner._enum_source(source, ns), ns

    def test_marks_each_enum_class_with_its_names_in_order(self):
        src = "class A(Enum):\n    Z = 1\n    # c\n    B = 2\n\n    def f(self, x=3):\n        return x == 1\n\nclass B(IntEnum):\n    Q = 1\n"
        out, ns = self.run_it(src)
        self.assertEqual(out.split("\n")[0], "@_gamekit_enum(('Z', 'B'))")
        self.assertIn("@_gamekit_enum(('Q',))\nclass B(IntEnum):", out)
        self.assertIn("_gamekit_enum", ns)

    def test_a_blank_line_above_the_class_takes_the_decorator_so_line_numbers_hold(self):
        src = "X = 1\n\n\nclass A(Enum):\n    Z = 1\n\n\nclass B(Enum):\n    Y = 2\n"
        out, _ = self.run_it(src)
        self.assertEqual(len(out.split("\n")), len(src.split("\n")))
        self.assertEqual(out.split("\n")[2], "@_gamekit_enum(('Z',))")
        self.assertEqual(out.split("\n")[3], "class A(Enum):")
        self.assertEqual(out.split("\n")[6], "@_gamekit_enum(('Y',))")
        self.assertEqual(len(self.run_it("X = 1\nclass A(Enum):\n    Z = 1\n")[0].split("\n")), 5)

    def test_leaves_decorated_and_plain_classes_alone(self):
        src = "@other\nclass A(Enum):\n    Z = 1\nclass B:\n    Y = 2\n"
        self.assertEqual(self.run_it(src)[0], src)

    def test_a_bare_finish_above_the_class_is_replaced_in_place(self):
        src = "X = 1\n  \n@finish\nclass A(Enum):\n    Z = 1\n@enum.finish\nclass B(Enum):\n    Y = 2\n"
        out, _ = self.run_it(src)
        self.assertEqual(
            out.split("\n")[2:8],
            ["@_gamekit_enum(('Z',))", "class A(Enum):", "    Z = 1", "@_gamekit_enum(('Y',))", "class B(Enum):", "    Y = 2"],
        )
        self.assertEqual(len(out.split("\n")), len(src.split("\n")))

    def test_a_real_enum_module_leaves_the_source_alone(self):
        from gamekit import runner

        src = "class A(Enum):\n    Z = 1\n"
        self.assertEqual(runner._enum_source(src, {}), src)


# Play a generated MP3 of silence through `music`, on the pump's thread where the build has one.
MP_MUSIC = r"""
import os
import time

import audiodev.auto
from audiodev.emulated_audio import NullPCMOutput
from audiodev.sample_out import AudioOut

try:
    import audiomp3
except ImportError:
    print("SKIP")
    raise SystemExit

audiodev.auto.audio_out = lambda fmt: AudioOut(NullPCMOutput(fmt))

from gamekit import audio

os.mkdir("music")
with open("music/silence.mp3", "wb") as f:
    f.write((b"\xff\xfb\x90\x00" + bytes(413)) * 80)
audio.music.play_once("silence")
start = time.ticks_ms()
ended = False
while not ended and time.ticks_diff(time.ticks_ms(), start) < 8000:
    audio.engine.service()
    ended = audio.music.tick(0.016)
    time.sleep_ms(16)
print("MUSIC", time.ticks_diff(time.ticks_ms(), start), ended, audio.music.is_playing())
"""


@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg generates the test clips")
class FileVoices(unittest.TestCase):
    """A compressed file under a pump thread plays from a ring this thread fills (omnipython#1683)."""

    def setUp(self):
        try:
            import audiocore
            import audiomixer
            from audiodev import pump
        except ImportError as exc:
            self.skipTest(str(exc))
        if not pump.available("Ring"):
            self.skipTest("no audiopump.Ring")
        from gamekit import audio

        self.core = audiocore
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        (root / "music").mkdir()
        self.path = root / "music" / "song.mp3"
        subprocess.run(
            ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=0.5",
             "-ac", "2", str(self.path)],
            check=True, timeout=15,
        )
        engine = audio._Engine()
        engine.mixer = audiomixer.Mixer(voice_count=audio.VOICES, sample_rate=44100, channel_count=2)
        engine._pump = pump  # as if the mixer were pulled on the pump's thread
        self.addCleanup(engine.reset)
        patcher = patch.object(audio, "engine", engine)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.engine = engine
        gamekit.music.set_base(str(root))
        self.addCleanup(gamekit.music.stop)

    def decoded(self):
        import audiomp3

        source = audiomp3.MP3Decoder(str(self.path))
        data = bytearray()
        status = 1
        while status == 1:
            status, block = self.core.get_buffer(source)
            data += bytes(block)
        source.deinit()
        return bytes(data)

    def pull(self, more, limit=4000):
        """Run frames while ``more()`` says so, and return what the mixer made."""
        out = bytearray()
        for _ in range(limit):
            self.engine.service()
            if not more():
                return bytes(out)
            out += bytes(self.core.get_buffer(self.engine.mixer)[1])
        self.fail("the voice never finished")

    def test_a_track_plays_to_its_end(self):
        pcm = self.decoded()
        gamekit.music.play_once("song")
        voice = self.engine.mixer.voice[0]
        self.assertIn(0, self.engine._feeds)
        heard = self.pull(lambda: voice.playing)
        # Every decoded byte, in order, then at most a few blocks of silence while it finishes.
        self.assertEqual(heard[:len(pcm)], pcm)
        self.assertLess(len(heard) - len(pcm), 4096)
        self.assertFalse(any(heard[len(pcm):]))
        self.assertEqual(self.engine._feeds, {})
        self.assertTrue(gamekit.music.tick(0.016))
        self.assertFalse(gamekit.music.is_playing())

    def test_long_loop_buffer_leaves_headroom_for_a_decoder_block(self):
        self.engine.loop_buffer_ms = 500
        gamekit.music.play("song")
        feed = self.engine._feeds[0][0]
        self.assertGreaterEqual(feed.ring.level(), 44100 * feed.sample.channel_count - 8192 - feed.block)
        self.assertGreater(feed.ring.space(), 0)
        before = feed.wrote
        for _ in range(32):
            self.core.get_buffer(self.engine.mixer)
        self.engine.service()
        self.assertGreater(feed.wrote, before)
        self.assertEqual(feed.ring.stats()[2:5], (0, 0, 0))
        gamekit.music.stop()

    def test_a_repeating_track_keeps_going_until_stopped(self):
        size = len(self.decoded())
        gamekit.music.play("song")
        made = [0]

        def more():
            made[0] += 1
            return made[0] * 512 < size * 3

        self.assertGreaterEqual(len(self.pull(more)), size * 2)
        self.assertTrue(self.engine.mixer.voice[0].playing)
        gamekit.music.stop()
        self.assertFalse(self.engine.mixer.voice[0].playing)
        self.assertEqual(self.engine._feeds, {})

    def test_an_effect_repeats_and_frees_its_voice(self):
        size = len(self.decoded())
        sound = gamekit.audio.Sound("song", str(self.path))
        sound.play(loops=1)
        index = sound._voice[0]
        heard = self.pull(lambda: self.engine.mixer.voice[index].playing or bool(self.engine._again))
        self.assertGreaterEqual(len(heard), size * 2)
        self.assertLess(len(heard), size * 2 + 8192)
        self.assertEqual(self.engine._feeds, {})


class WorkerMusic(unittest.TestCase):
    def setUp(self):
        from audiodev import pump
        from gamekit import audio
        from test_pump import FakeAudiocore, FakeDecode, FakeEngine, FakeSample

        self.native = FakeEngine()
        self.workers = []

        def decode(*args, **kwargs):
            worker = FakeDecode(*args, **kwargs)
            self.workers.append(worker)
            return worker

        self.native.Decode = decode
        self.enterContext(patch.object(audio, "_sleep_ms", lambda ms: self.workers[-1].step()))
        self.enterContext(patch.object(pump, "module", return_value=self.native))
        self.audiocore = FakeAudiocore()
        self.enterContext(patch.dict(sys.modules, audioutility=object(), audiocore=self.audiocore))
        self.engine = audio._Engine()
        self.engine.mixer = FakeMixer()
        self.engine._pump = pump
        self.engine.loop_buffer_ms = 500
        self.enterContext(patch.object(audio, "engine", self.engine))
        self.music = audio.Music()
        self.voice = self.engine.mixer.voice[0]
        self.source = FakeSample(name="VorbisDecoder", sample_rate=audio.RATE)
        self.source.file = self.enterContext(tempfile.TemporaryFile())
        self.addCleanup(self.music.stop)
        self.source.file.write(b"ab")
        self.source.deinit = unittest.mock.Mock()
        self.enterContext(patch.dict(sys.modules, audiovorbis=types.SimpleNamespace(
            VorbisDecoder=lambda path: self.source)))
        self.enterContext(patch.object(self.music, "_find", return_value="song.ogg"))

    def test_looping_music_keeps_playing_until_stopped(self):
        # The real Decode constructor queues compressed bytes before the
        # worker starts. Stage a long first lap in the stand-in.
        contents = b"abcdefghijk"
        self.source.file.seek(0)
        self.source.file.write(contents)
        make_decode = self.native.Decode

        def decode_with_reserve(*args, **kwargs):
            worker = make_decode(*args, **kwargs)
            for _ in contents:
                worker.step()
                worker.feed()
            return worker

        self.native.Decode = decode_with_reserve
        self.music.set_volume(0.4)
        self.music.play("song")
        decode = self.voice.sample
        self.assertEqual(decode.stats()[5], len(contents) * 1024)
        self.assertTrue(decode.loop)
        self.assertFalse(self.voice.loop)
        self.assertEqual(self.voice.level, 0.4)
        for expected in contents * 2:
            decode.step()
            self.assertEqual(decode.next_block(), bytes([expected]) * 1024)
            self.engine.service()
            self.engine.service()
            self.assertTrue(self.voice.playing)
        self.music.stop()
        self.assertEqual(decode.stops, 1)
        self.source.deinit.assert_called_once()

    def test_short_first_lap_uses_pcm_without_reopening_the_worker(self):
        from gamekit import audio
        from test_pump import FakeRing

        self.engine.loop_buffer_ms = 0
        with patch.object(audio, "_ticks_us", side_effect=(0, 0, 20000)):
            self.music.play("song")
        self.assertTrue(self.voice.playing)
        self.assertIsInstance(self.voice.sample, FakeRing)
        self.assertEqual(self.workers[0].decoded, 1024)
        self.assertEqual(self.workers[0].feeds, 0)
        self.assertEqual(self.workers[0].stops, 1)
        self.assertEqual(self.source.file.tell(), 2)

    def test_decode_failure_before_first_block_releases_the_source(self):
        from test_pump import FakeDecode

        with patch.object(FakeDecode, "stats", return_value=(0, 0, 0, 0, 3, 0, 0, -7)):
            with self.assertRaisesRegex(OSError, r"Vorbis decode failed \(-7\)"):
                self.music.play_once("song")
        self.assertFalse(self.voice.playing)
        self.assertEqual(self.engine._feeds, {})
        self.assertEqual(self.workers[0].stops, 1)
        self.assertEqual(self.source.file.tell(), 2)
        self.source.deinit.assert_called_once()

    def test_decode_start_timeout_uses_the_original_pcm_ring(self):
        from gamekit import audio
        from test_pump import FakeRing

        with patch.object(audio, "_ticks_us", side_effect=(0, 20000)):
            self.music.play_once("song")
        self.assertTrue(self.voice.playing)
        self.assertIsInstance(self.voice.sample, FakeRing)
        self.assertEqual(self.workers[0].stops, 1)
        self.assertEqual(self.source.file.tell(), 2)
        self.music.stop()
        self.source.deinit.assert_called_once()

    def test_native_borrows_the_file_and_leaves_pcm_reads_to_the_worker(self):
        with (patch.object(self.audiocore, "get_buffer") as pull,
              patch.object(self.audiocore, "reset_buffer") as reset):
            self.music.play_once("song")
            decode = self.voice.sample
            self.assertIs(decode.file, self.source.file)
            self.assertEqual((decode.codec, decode.ahead), ("vorbis", 65536))
            feeds = decode.feeds
            self.engine.service()
            self.assertEqual(decode.feeds, feeds + 1)
            pull.assert_not_called()
            reset.assert_not_called()
        self.music.stop()
        self.assertEqual(self.source.file.tell(), 2)
        self.assertFalse(self.source.file.closed)

    def test_files_without_worker_support_use_the_pcm_ring(self):
        from test_pump import FakeRing

        file = self.source.file
        for source_file in (None, types.SimpleNamespace(readinto=lambda buf: 0),
                            types.SimpleNamespace(readinto=file.readinto, seek=file.seek,
                                                  tell=file.tell, seekable=lambda: False)):
            with self.subTest(source_file=source_file):
                self.source.file = source_file
                self.music.play_once("song")
                self.assertIsInstance(self.voice.sample, FakeRing)
                self.music.stop()
        self.source.file = file
        del self.native.Decode
        self.music.play_once("song")
        self.assertIsInstance(self.voice.sample, FakeRing)
        self.assertEqual(self.workers, [])

    def test_oversized_headers_use_the_pcm_ring(self):
        from test_pump import FakeRing

        def reject_headers(stream, **kwargs):
            self.assertEqual(stream.read(1), b"a")
            raise ValueError("headers are larger than ahead")

        self.native.Decode = reject_headers
        self.music.play_once("song")
        self.assertIsInstance(self.voice.sample, FakeRing)
        self.assertEqual(self.source.file.tell(), 2)
        self.assertFalse(self.source.file.closed)

    def test_worker_start_error_surfaces_and_restores_the_file(self):
        def fail(stream, **kwargs):
            self.assertEqual(stream.read(1), b"a")
            raise OSError("the driver has no decode worker")

        self.native.Decode = fail
        with self.assertRaisesRegex(OSError, "the driver has no decode worker"):
            self.music.play_once("song")
        self.assertFalse(self.voice.playing)
        self.assertEqual(self.source.file.tell(), 2)
        self.source.deinit.assert_called_once()

    def test_rate_override_reaches_the_mixer_resampler(self):
        from test_pump import FakeDecode

        self.engine.rate = 48000
        converter = unittest.mock.Mock()
        resampler = unittest.mock.Mock(return_value=converter)
        with (patch.object(FakeDecode, "sample_rate", 22050),
              patch.dict(sys.modules, audiospeed=types.SimpleNamespace(Resampler=resampler))):
            self.music.play_once("song")
            feed = self.engine._feeds[0][0]
            self.assertEqual(feed.ring.sample_rate, 44100)
        resampler.assert_called_once_with(feed.ring)
        self.assertIs(self.voice.sample, converter)
        self.assertEqual(self.workers[0].stops, 1)
        self.assertEqual(self.source.file.tell(), 2)

    def test_one_shot_releases_only_after_the_mixer_consumes_the_tail(self):
        self.music.play_once("song")
        decode = self.voice.sample
        for expected in b"ab":
            decode.step()
            self.assertEqual(decode.next_block(), bytes([expected]) * 1024)
            self.engine.service()
        decode.step()
        self.engine.service()
        self.assertEqual(decode.stops, 0, "the voice still holds its last block")
        self.assertIsNone(decode.next_block())
        self.voice.stop()  # the mixer saw native GET_BUFFER_DONE
        self.engine.service()
        self.assertEqual(self.engine._feeds, {})
        self.assertEqual(decode.stops, 1)
        self.source.deinit.assert_called_once()
        self.assertTrue(self.music.tick(0.016))


# A speaker capability that takes any rate.
ANY_RATE = types.SimpleNamespace(rates=None)


class SpeakerChoice(unittest.TestCase):
    """The board's own speaker is used when it can play a mixer, else the computer's (omnipython#1684)."""

    def open_on(self, board, implementation="micropython"):
        """Run `ensure` with ``board`` as `board_peripherals`; return the engine and the host's factory."""
        import audiodev.auto
        from gamekit import audio

        engine = audio._Engine()
        host = unittest.mock.Mock(capability=ANY_RATE)
        fake_sys = unittest.mock.Mock()
        fake_sys.implementation.name = implementation
        with (
            patch.dict(sys.modules, {"board_peripherals": board, "audiomixer": unittest.mock.Mock()}),
            patch.object(audio, "sys", fake_sys),
            patch.object(audiodev.auto, "audio_out", host),
        ):
            engine.ensure()
        return engine, host

    def board(self, roles=("audio_out",), **attrs):
        board = unittest.mock.Mock(spec=["PERIPHERALS", *roles, *attrs], PERIPHERALS=frozenset(roles), **attrs)
        if "audio_out" in roles:
            board.audio_out.capability = ANY_RATE
        return board

    def test_a_board_speaker_is_picked(self):
        board = self.board()
        engine, host = self.open_on(board)
        self.assertIsNone(engine.error)
        self.assertIs(engine.out, board.audio_out.return_value)
        fmt = board.audio_out.call_args.args[0]
        self.assertEqual((fmt.rate, fmt.channels, fmt.bits), (44100, 2, 16))
        host.assert_not_called()

    def test_a_computer_and_a_board_without_a_usable_speaker_use_the_host_backends(self):
        tone = self.board(AUDIO_OUT=unittest.mock.Mock(kind="tone"))
        cases = (
            ("no board_peripherals", None, "cpython"),
            ("no speaker", self.board(roles=()), "micropython"),
            ("tone only", tone, "micropython"),
            ("CircuitPython I2SOut", self.board(), "circuitpython"),
        )
        for label, board, implementation in cases:
            with self.subTest(label):
                engine, host = self.open_on(board, implementation)
                self.assertIs(engine.out, host.return_value)
                if board is not None and "audio_out" in board.PERIPHERALS:
                    board.audio_out.assert_not_called()

    def test_a_speaker_that_cannot_play_the_rate_is_silent(self):
        board = self.board()
        board.audio_out.side_effect = ValueError("this board can clock 16000 Hz; asked for 44100")
        engine, _ = self.open_on(board)
        self.assertIsNone(engine.out)
        self.assertIs(engine.error, board.audio_out.side_effect)


class HostAudioOutput(unittest.TestCase):
    def setUp(self):
        import audiodev.auto
        import boarddev
        from gamekit import audio

        self.engine = audio._Engine()
        self.enterContext(patch.object(audio, "engine", self.engine))
        # Bring a mixer of our own, so these tests run where audiodsp isn't installed.
        self.enterContext(patch.dict(sys.modules, {
            "audiomixer": types.SimpleNamespace(Mixer=lambda **kw: types.SimpleNamespace(
                sample_rate=kw["sample_rate"], voice=[FakeVoice() for _ in range(kw["voice_count"])],
            )),
            "audiocore": types.SimpleNamespace(RawSample=lambda pcm, **_: pcm),
        }))
        self.output = unittest.mock.Mock(pumped=False)
        self.factory = unittest.mock.Mock(
            return_value=self.output, capability=types.SimpleNamespace(rates=(48000,)),
        )
        self.board = types.SimpleNamespace(
            PERIPHERALS={"audio_out"},
            audio_out=unittest.mock.Mock(
                capability=ANY_RATE, return_value=unittest.mock.Mock(pumped=False),
            ),
        )
        self.enterContext(patch.object(boarddev, "audio_provider", return_value=self.board))
        self.auto = self.enterContext(patch.object(audiodev.auto, "audio_out", capability=ANY_RATE))
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (folder / "sounds").mkdir()
        write_wav(folder / "sounds" / "beep.wav")
        self.path = folder / "game.py"
        self.path.write_text("sounds.beep.play()\n")
        self.display = FakeDisplay(48, 32)

    def run_game(self, **kwargs):
        game = gamekit.run(str(self.path), display=self.display, **kwargs)
        self.addCleanup(game.close)
        return game

    def test_host_factory_opens_before_the_first_frame_with_the_mixer_format(self):
        game = self.run_game(audio_out=self.factory, start_loop=False)
        self.factory.assert_called_once()
        self.board.audio_out.assert_not_called()
        self.auto.assert_not_called()
        fmt = self.factory.call_args.args[0]
        self.assertEqual((fmt.rate, fmt.channels, fmt.bits), (48000, 2, 16))
        self.assertEqual(self.engine.mixer.sample_rate, fmt.rate)
        self.output.play.assert_called_once_with(self.engine.mixer)
        self.output.pause.assert_called_once_with()
        self.output.resume.assert_not_called()
        game.step()
        self.output.resume.assert_called_once_with()
        game.step()
        self.output.service.assert_called_once_with()
        self.assertIsNone(game.audio_error)

    def test_close_releases_host_output_and_restores_board_choice(self):
        game = self.run_game(audio_out=self.factory, start_loop=False)
        game.close()
        game.close()
        self.assertEqual(self.output.method_calls[-2:], [
            unittest.mock.call.stop(), unittest.mock.call.close(),
        ])
        self.output.close.assert_called_once_with()
        self.assertIsNone(self.engine._factory)
        self.run_game(start_loop=False)
        self.board.audio_out.assert_called_once()
        self.factory.assert_called_once()

    def test_open_failure_keeps_the_game_running_and_silent(self):
        error = RuntimeError("Selected output is unavailable")
        self.factory.side_effect = error
        game = self.run_game(audio_out=self.factory, start_loop=False)
        game.step()
        game.ns["sounds"].beep.play()
        self.assertEqual(game.frames, 1)
        self.assertTrue(game.running)
        self.factory.assert_called_once()
        self.board.audio_out.assert_not_called()
        self.auto.assert_not_called()
        self.assertIsNone(self.engine.out)
        self.assertIsNone(self.engine.mixer)
        self.assertIs(game.audio_error, error)
        with self.assertRaises(AttributeError):
            game.audio_error = None

    def test_next_game_retries_and_starts_without_the_old_error(self):
        error = RuntimeError("Selected output is unavailable")
        self.factory.side_effect = [error, self.output]
        first = self.run_game(audio_out=self.factory, frames=1)
        self.assertIs(first.audio_error, error)
        second = self.run_game(audio_out=self.factory, start_loop=False)
        self.assertEqual(self.factory.call_count, 2)
        self.assertIs(self.engine.out, self.output)
        self.assertIsNone(second.audio_error)
        self.assertIs(first.audio_error, error)

    def test_game_constructor_uses_the_factory_and_closes_a_failed_setup(self):
        game = gamekit.Game({}, base=str(self.path.parent), display=self.display, audio_out=self.factory)
        self.addCleanup(game.close)
        error = OSError("Could not start the mixer")
        self.output.play.side_effect = error
        self.factory.assert_not_called()
        game.ns["sounds"].beep.play()
        self.factory.assert_called_once()
        self.assertIs(game.audio_error, error)
        self.assertIsNone(self.engine.out)
        self.output.stop.assert_called_once_with()
        game.close()
        self.output.close.assert_called_once_with()


class SixteenKilohertzSpeaker(unittest.TestCase):
    """A speaker that offers only 16 kHz still gets sound (omnipython#1688)."""

    def setUp(self):
        import audiodev
        from gamekit import audio

        self.audio = audio
        self.opened = []
        capability = audiodev.AudioCapability(
            audiodev.AudioFormat(16000, 2, 16), rates=(16000,), channels=(1, 2),
        )

        def open_speaker(fmt=None):
            # The real refusal: an unlisted rate raises, as it does on a board.
            audiodev.negotiate(capability, fmt)
            self.opened.append(fmt)
            return unittest.mock.Mock(pumped=False)

        self.board = types.SimpleNamespace(
            PERIPHERALS=frozenset(["audio_out"]),
            AUDIO_OUT=capability,
            audio_out=audiodev.AudioFactory(open_speaker, capability),
        )
        self.engine = audio._Engine()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for each in (
            patch.dict(sys.modules, {"board_peripherals": self.board}),
            patch.object(audio, "engine", self.engine),
            # Notes made at one rate must not leak into a test at another.
            patch.object(audio.tone, "_cache", {}),
        ):
            each.start()
            self.addCleanup(each.stop)

    def need_mixer(self):
        try:
            import audiocore  # noqa: F401
            import audiomixer  # noqa: F401
            import audiospeed  # noqa: F401
        except ImportError as exc:
            self.skipTest(str(exc))

    def read(self):
        import audiocore

        _, block = audiocore.get_buffer(self.engine.mixer)
        return memoryview(block).cast("B").cast("h")

    def test_the_speaker_opens_at_the_rate_it_offers(self):
        mixer = unittest.mock.Mock()
        with patch.dict(sys.modules, {"audiomixer": mixer}):
            self.assertTrue(self.engine.ensure(), self.engine.error)
        self.assertIsNone(self.engine.error)
        self.assertEqual(self.engine.rate, 16000)
        self.assertEqual(mixer.Mixer.call_args.kwargs["sample_rate"], 16000)
        self.assertEqual([fmt.rate for fmt in self.opened], [16000])

    def test_a_speaker_with_any_rate_or_44100_keeps_44100(self):
        for rates in (None, (16000, 44100, 48000)):
            with self.subTest(rates=rates):
                opener = types.SimpleNamespace(capability=types.SimpleNamespace(rates=rates))
                self.assertEqual(self.audio._rate_offered(opener), 44100)
        self.assertEqual(self.audio._rate_offered(object()), 44100)

    def test_the_nearest_offered_rate_is_picked(self):
        opener = types.SimpleNamespace(capability=types.SimpleNamespace(rates=(8000, 16000, 48000)))
        self.assertEqual(self.audio._rate_offered(opener), 48000)

    def test_a_wav_and_a_tone_are_made_at_that_rate(self):
        self.need_mixer()
        gamekit.sounds.set_base(str(make_game_dir(self.tmp.name)))
        # 100 ms at 16 kHz is 1600 frames of two samples, even when asked before the speaker is open.
        self.assertAlmostEqual(gamekit.sounds.beep.get_length(), 0.1, places=3)
        self.assertEqual(self.engine.rate, 16000)
        self.assertEqual(len(gamekit.sounds.beep._wav()), 1600 * 2)
        note = gamekit.tone.create("A4", 0.1)
        self.assertEqual(len(note._pcm), 1600 * 2)
        note.play()
        self.assertTrue(self.engine.mixer.voice[1].playing)
        self.assertTrue(any(self.read()))

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg generates the test clips")
    def test_compressed_files_are_converted_to_the_mixer_rate(self):
        self.need_mixer()
        base = make_game_dir(self.tmp.name)
        gamekit.sounds.set_base(str(base))
        for ext in ("ogg", "mp3"):
            with self.subTest(format=ext):
                path = base / "sounds" / f"tick_{ext}.{ext}"
                subprocess.run(
                    ["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                     "sine=frequency=440:sample_rate=44100:duration=0.3", "-ac", "2", str(path)],
                    check=True, timeout=15,
                )
                getattr(gamekit.sounds, path.stem).play()
                frames = 0
                heard = False
                for _ in range(200):
                    pcm = self.read()
                    frames += len(pcm) // 2
                    heard |= any(pcm)
                    if not self.engine.mixer.voice[1].playing:
                        break
                self.assertTrue(heard)
                # 0.3 s is 4800 frames at 16 kHz and 13,230 at 44.1 kHz; MP3 adds some padding.
                self.assertGreater(frames, 4000)
                self.assertLess(frames, 6500)

    def test_a_converter_on_a_plain_sample_is_released_with_its_voice(self):
        self.need_mixer()
        import audiocore
        import audiospeed

        made = []
        freed = []

        class Tracked(audiospeed.Resampler):
            def __init__(self, source):
                super().__init__(source)
                made.append(self)

            def deinit(self):
                freed.append(self)  # a deinit'd converter refuses attribute reads
                super().deinit()

        def clip(rate):
            return audiocore.RawSample(array.array("h", bytes(2000)), sample_rate=rate, channel_count=2)

        with patch.object(audiospeed, "Resampler", Tracked):
            self.assertTrue(self.engine.ensure(), self.engine.error)
            self.engine.start(1, clip(8000))
            self.assertEqual(len(made), 1)
            self.assertEqual(freed, [])
            self.engine.halt(1)
            self.assertEqual(freed, [made[0]])
            # Replacing a sound frees the converter it had, and a sample at the mixer's rate has none.
            self.engine.start(2, clip(8000))
            self.engine.start(2, clip(16000))
            self.assertEqual(len(made), 2)
            self.assertEqual(freed, [made[0], made[1]])
            self.engine.halt(2)
            # Closing the speaker frees the converter of a sound still playing.
            self.engine.start(3, clip(8000))
            self.engine.reset()
            self.assertEqual(freed, [made[0], made[1], made[2]])


class MicroPythonGame(unittest.TestCase):
    """A whole Pygame Zero game run headless on the Unix MicroPython port."""

    def run_script(self, files, main):
        exe = _mprun.need_micropython(self)
        root = Path(_env.ROOT)
        with tempfile.TemporaryDirectory() as tmp:
            make_game_dir(tmp)
            for name, body in files.items():
                (Path(tmp) / name).write_text(body)
            parts = [str(root / part) for part in ("lib", "packages/gamekit", "packages/gamekit-compat")]
            pyg_dir = os.environ.get("OMNIPYTHON_GAMEKIT_PYGRAPHICS")
            if pyg_dir:
                parts.append(pyg_dir)
            path = ":".join(parts)
            done = subprocess.run(
                [exe, main], cwd=tmp, env={**os.environ, "MICROPYPATH": path},
                capture_output=True, text=True, timeout=120, check=False,
            )
        self.assertEqual(done.returncode, 0, (done.stdout + "\n" + done.stderr).strip())
        return done.stdout.splitlines()

    def test_game_runs_on_micropython(self):
        lines = self.run_script({"game.py": MP_GAME, "run.py": MP_DRIVER}, "run.py")
        line = next(ln for ln in lines if ln.startswith("RESULT")).split()
        self.assertEqual(line[1], str(160 * 120 * 2))
        self.assertEqual(line[2:5], ["True", "True", "6"])
        self.assertEqual(line[5], "1")
        self.assertGreater(int(line[6]), 0)
        extra = next(ln for ln in lines if ln.startswith("EXTRA")).split()
        # The PNG's second pixel column is transparent, the WAV is 100 ms, and the Enum works unmetaclassed.
        self.assertEqual(extra[1:], ["255", "0", "100", "PLAY", "2", "True"])

    def test_display_size_and_sized_actor_on_micropython(self):
        script = """
import gamekit

class Display:
    width, height = 128, 80

    def blit_rect(self, buf, x, y, w, h):
        offset = (31 + w * 2) * 2
        print("FRAME", w, h, tuple(buf[offset:offset + 4]))

game = gamekit.run("game.py", display=Display(), size="display", start_loop=False)
game.step()
game.close()
"""
        source = """
actor = Actor("block", anchor=("left", "top"), width=32)
assert (WIDTH, HEIGHT, actor.width, actor.height) == (128, 80, 32, 32)
actor.height = 16
actor.width = 32

def draw():
    actor.draw()
"""
        lines = self.run_script({"game.py": source, "run.py": script}, "run.py")
        # The 32-pixel red block ends at column 31: column 32 is background.
        self.assertIn("FRAME 128 80 (0, 248, 0, 0)", lines)

    def test_storage_saves_on_micropython(self):
        script = (
            "import json, gamekit\n"
            "st = gamekit.Storage()\n"
            "st.path = 'best.json'\n"
            "st['best'] = 7\n"
            "st.save()\n"
            "print('SAVED', json.load(open('best.json'))['best'])\n"
        )
        lines = self.run_script({"save.py": script}, "save.py")
        self.assertIn("SAVED 7", lines)

    def test_a_music_file_plays_to_its_end(self):
        lines = self.run_script({"music.py": MP_MUSIC}, "music.py")
        if "SKIP" in lines:
            self.skipTest("this interpreter has no audiomp3")
        line = next(ln for ln in lines if ln.startswith("MUSIC")).split()
        # 80 MP3 frames of 1152 samples are 2.09 s. It used to end, or raise, on the second frame.
        self.assertGreater(int(line[1]), 1800)
        self.assertEqual(line[2:], ["True", "False"])

    def test_png_alpha_on_micropython(self):
        cases = alpha_cases()
        cut = filtered_png(4, 4, 6, [bytes(16)] * 2, 0)  # two rows where the header says four
        cut = cut[:20] + struct.pack(">I", 4) + cut[24:]
        lines = self.run_script(
            {
                "alpha.py": "from gamekit import art\n"
                "print('ALPHA', [art.png_alpha(d, w, h) == a for d, w, h, a in %r].count(True))\n"
                "try:\n    art.png_alpha(%r, 4, 4)\nexcept (ValueError, IndexError):\n    print('SHORT')\n"
                % (cases, cut)
            },
            "alpha.py",
        )
        self.assertIn("ALPHA %d" % len(cases), lines)
        self.assertIn("SHORT", lines)

    def test_unfinished_enum_iterates_like_snake_needs(self):
        lines = self.run_script({"enums.py": MP_ENUMS.replace("GAME", repr(MP_ENUM_GAME), 1), "dummy": ""}, "enums.py")
        self.assertIn("ENUMS [(1, 0), (0, -1)] 3 UP True (-1, 0) True 0 3", lines)

    def test_a_finished_enum_iterates_too(self):
        game = MP_ENUM_GAME.replace("class Direction", "@finish\nclass Direction").replace("from enum import Enum", "from enum import Enum, finish")
        lines = self.run_script({"enums.py": MP_ENUMS.replace("GAME", repr(game), 1)}, "enums.py")
        self.assertIn("ENUMS [(1, 0), (0, -1)] 3 UP True (-1, 0) True 0 3", lines)

    def test_pgzrun_fills_what_games_import_and_check(self):
        lines = self.run_script({"gaps.py": MP_GAPS}, "gaps.py")
        self.assertIn("GAPS True 5.0 [2, 3, 4] True True", lines)
        self.assertIn("VERSION True True True 1.2.1! True 1 5", lines)

    def test_islice_is_there_for_snake(self):
        lines = self.run_script({"islice.py": MP_ISLICE}, "islice.py")
        self.assertIn("ISLICE [2, 3, 4] [0, 1, 2] [1, 3, 5] [8, 9] [] True", lines)

    def test_product_is_there_for_maze(self):
        lines = self.run_script({"product.py": MP_PRODUCT}, "product.py")
        self.assertIn("PRODUCT [(0, 0), (0, 1), (1, 0), (1, 1), (2, 0), (2, 1)] [(0, 0), (0, 1), (1, 0), (1, 1)] [()] []", lines)

    def test_cycle_is_there_for_the_tones_example(self):
        lines = self.run_script({"cycle.py": MP_CYCLE}, "cycle.py")
        self.assertIn("CYCLE [1, 2, 3, 1, 2, 3, 1] [] True", lines)

    def test_an_itertools_with_some_names_keeps_them(self):
        lines = self.run_script({"partial.py": MP_PARTIAL_ITERTOOLS}, "partial.py")
        self.assertIn("PARTIAL native [1, 2] [(0,), (1,)]", lines)

    def test_names_are_there_after_importing_pgzrun(self):
        lines = self.run_script({"early.py": MP_EARLY}, "early.py")
        self.assertIn("EARLY 3 Screen Keyboard Clock Keymods", lines)

    def test_direct_script_runs_through_pgzrun_go(self):
        lines = self.run_script({"direct.py": MP_DIRECT_GO}, "direct.py")
        line = next(ln for ln in lines if ln.startswith("DIRECT")).split()
        self.assertEqual(int(line[1]), 3)
        self.assertEqual(line[2], "7")
        self.assertGreaterEqual(int(line[3]), 1)


MP_GAPS = """
import pgzrun
import pgzero
from random import shuffle
from math import hypot
from collections import deque
import sys

cards = list(range(12))
shuffle(cards)
trail = deque(maxlen=3)
for n in range(5):
    trail.append(n)
parts = [int(s) if s.isnumeric() else s for s in pgzero.__version__.split(".")]
print("VERSION", pgzero.__version__ == "1.2.1", "1.2.1" == pgzero.__version__, pgzero.__version__.startswith("1."), pgzero.__version__ + "!", "2.1" in pgzero.__version__, {pgzero.__version__: 1}["1.2.1"], len(pgzero.__version__))
print("GAPS", sorted(cards) == list(range(12)), hypot(3, 4), list(trail), sys.version_info >= (3, 6), parts >= [1, 2])
"""


MP_ENUMS = """
import gamekit


class Disp:
    width = 160
    height = 120

    def blit_rect(self, buf, x, y, w, h):
        pass


open("enum_game.py", "w").write(GAME)
g = gamekit.run("enum_game.py", display=Disp(), start_loop=False, base=".")
d = g.ns["Direction"]
print("ENUMS", [m.value for m in list(d)[:2]], len(d), d["UP"].name, d.UP in d, g.ns["FROM_KEY"][1].value,
      d.RIGHT.opposite() is d.LEFT, g.ns["SUM"], len(d.__members__))
"""

MP_ENUM_GAME = """
from enum import Enum


class Direction(Enum):
    RIGHT = (1, 0)
    UP = (0, -1)
    LEFT = (-1, 0)

    def opposite(self):
        x, y = self.value
        return Direction((-x, -y))


FROM_KEY = {1: Direction.LEFT}
SUM = sum(d.value[0] for d in Direction)
"""

MP_ISLICE = """
import pgzrun
from itertools import islice

tail = iter(range(10))
rest = list(islice(range(5), 2, None))
print("ISLICE", rest, list(islice(range(5), 3)), list(islice(range(6), 1, None, 2)),
      list(islice(tail, 8, None)), list(islice([], 1, None)), next(tail, "end") == "end")
"""

MP_PRODUCT = """
import pgzrun
from itertools import product

print("PRODUCT", list(product(range(3), range(2))), list(product(range(2), repeat=2)), list(product()), list(product([], range(2))))
"""

MP_CYCLE = """
import pgzrun
import itertools

loop = itertools.cycle([1, 2, 3])
print("CYCLE", [next(loop) for _ in range(7)], list(itertools.cycle([])), hasattr(itertools, "cycle"))
"""


MP_PARTIAL_ITERTOOLS = """
import sys


class Native:
    def cycle(items):
        return "native"

    def islice(items, *args):
        return [1, 2]


sys.modules["itertools"] = Native
import pgzrun
import itertools

print("PARTIAL", itertools.cycle(()), itertools.islice(range(9), 2), list(itertools.product(range(2))))
"""


class SourceSizedDisplay(FakeDisplay):
    """A desktop-style display that can draw at a size other than its window's."""

    def __init__(self, width=320, height=240):
        super().__init__(width, height)
        self.source_sizes = []

    def set_source_size(self, width, height):
        self.source_sizes.append((width, height))
        self.width, self.height = width, height


class SourceSizeTests(unittest.TestCase):
    def test_a_display_that_scales_gets_the_games_own_size(self):
        display = SourceSizedDisplay(1380, 828)
        game = gamekit.run({"WIDTH": 40, "HEIGHT": 30}, display=display, start_loop=False)
        self.assertEqual(display.source_sizes, [(40, 30)])
        self.assertEqual((game.canvas.screen_w, game.canvas.screen_h), (40, 30))

    def test_a_display_without_it_keeps_its_own_size(self):
        game = gamekit.run({"WIDTH": 40, "HEIGHT": 30}, display=FakeDisplay(80, 60), start_loop=False)
        self.assertEqual((game.canvas.screen_w, game.canvas.screen_h), (80, 60))


if __name__ == "__main__":
    unittest.main()
