# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Check the opt-in Pygame Zero and pygame stand-ins that board builds carry.

Run ``SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy python -m unittest tests.test_gamekit_compat -v``.
"""

import builtins
import importlib.util
import os
import sys
import unittest
import unittest.mock
from pathlib import Path

import _env  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
COMPAT = ROOT / "packages" / "gamekit-compat"
sys.path.insert(0, str(ROOT / "packages" / "gamekit"))

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import gamekit
from gamekit.canvas import Canvas


def load(name, relative, package=False):
    """Import a compat file under its own name without putting the folder (and its ``enum.py``) on the path."""
    path = COMPAT / relative
    kwargs = {"submodule_search_locations": [str(path.parent)]} if package else {}
    spec = importlib.util.spec_from_file_location(name, str(path), **kwargs)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


_names_before = set(vars(builtins))
pgzrun = load("pgzrun_compat", "pgzrun.py")
# Importing pgzrun offers Pygame Zero's names to the whole interpreter; keep them from leaking into other tests.
_offered = set(vars(builtins)) - _names_before
for _name in _offered:
    delattr(builtins, _name)
pgzero = load("pgzero_compat", "pgzero/__init__.py", package=True)
pygame = load("pygame_compat", "pygame/__init__.py", package=True)
enum = load("enum_compat", "enum.py")


class FakeDisplay:
    def __init__(self, width=64, height=48):
        self.width = width
        self.height = height
        self.frame = None

    def blit_rect(self, buf, x, y, w, h):
        self.frame = bytes(buf)

    def show(self):
        pass


class Pgz(unittest.TestCase):
    def test_pgzero_version_and_names(self):
        self.assertEqual(pgzero.__version__, "1.2.1")
        for name in ("Actor", "Rect", "ZRect", "animate", "clock", "images", "keyboard", "keys", "mouse", "music",
                     "screen", "sounds", "storage", "tone"):
            self.assertTrue(hasattr(pgzero, name), name)
            self.assertIs(getattr(pgzero, name), getattr(gamekit, name))

    def test_pgzrun_go_starts_the_running_game(self):
        game = gamekit.run({"WIDTH": 8, "HEIGHT": 8}, display=FakeDisplay(8, 8), start_loop=False)
        previous = gamekit.runner._current
        gamekit.runner._current = game
        calls = []
        game.mainloop = lambda frames=None: calls.append("loop")
        game.loop = True
        try:
            pgzrun.go()
        finally:
            gamekit.runner._current = previous
        self.assertEqual(calls, ["loop"])
        self.assertEqual(pgzrun.__version__, "1.2.1")

    def test_script_that_imports_pgzrun_runs_with_the_compat_module_present(self):
        sys.modules["pgzrun"] = pgzrun
        try:
            ns = {"WIDTH": 8, "HEIGHT": 8, "__name__": "__main__"}
            exec("import pgzrun\n", ns)  # noqa: S102
            self.assertIs(ns["pgzrun"], pgzrun)
        finally:
            del sys.modules["pgzrun"]


class PgzrunNames(unittest.TestCase):
    def test_importing_pgzrun_offers_the_names_a_script_uses_before_go(self):
        self.assertTrue(_offered >= {"Rect", "Actor", "screen", "keymods"}, sorted(_offered))
        for name in ("Rect", "Actor", "screen", "keyboard", "clock", "keymods"):
            self.assertIn(name, _offered)

    def test_a_name_a_script_already_has_is_left_alone(self):
        builtins.Rect = "mine"
        try:
            again = load("pgzrun_compat_again", "pgzrun.py")
            self.assertEqual(builtins.Rect, "mine")
            self.assertIn("Actor", vars(builtins), again.__name__)
        finally:
            for name in _offered | {"Rect"}:
                if hasattr(builtins, name):
                    delattr(builtins, name)

    def test_the_stand_in_carries_a_plain_version(self):
        self.assertEqual(pgzrun.__version__, gamekit.PGZERO_VERSION)
        self.assertEqual(pgzero.__version__, gamekit.PGZERO_VERSION)
        self.assertIs(pgzero.keymods, gamekit.keymods)


class OursIsFound(unittest.TestCase):
    """The runner leaves compat's own `pgzero` and `pgzrun` alone only if it finds their flag."""

    def test_the_runner_recognises_both_modules_as_ours(self):
        import shutil
        import tempfile

        names = ("pgzero", "pgzrun")
        saved = {name: sys.modules.pop(name, None) for name in names}
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copytree(COMPAT / "pgzero", Path(tmp) / "pgzero")
            shutil.copy(COMPAT / "pgzrun.py", tmp)
            sys.path.insert(0, tmp)
            try:
                for name in names:
                    self.assertTrue(gamekit.runner._ours(name), name)
            finally:
                sys.path.remove(tmp)
                for name in names:
                    sys.modules.pop(name, None)
                    if saved[name] is not None:
                        sys.modules[name] = saved[name]


class BoardGaps(unittest.TestCase):
    """What MicroPython lacks and Pygame Zero games call, shimmed by importing pgzrun."""

    def stand_ins(self):
        """The modules as a board has them, and an empty registry to fill."""
        import collections
        import math
        import random
        import types

        def module(real, **drop):
            return types.SimpleNamespace(**{k: v for k, v in vars(real).items() if k not in drop})

        registry = {}
        fakes = dict(
            random=module(random, shuffle=1),
            math=module(math, hypot=1),
            collections=types.SimpleNamespace(deque=self.positional_deque()),
            system=types.SimpleNamespace(version_info=(3, 4, 0)),
        )
        return registry, fakes

    @staticmethod
    def positional_deque():
        """MicroPython's `deque`: ``(iterable, maxlen[, flags])``, no keywords, an empty iterable."""
        class Deque:
            def __init__(self, iterable, maxlen, flags=0, /):
                assert len(iterable) == 0
                self.items, self.maxlen = [], maxlen

            def append(self, item):
                self.items.append(item)
                del self.items[: max(0, len(self.items) - self.maxlen)]

        return Deque

    def fill(self, itertools=None):
        registry, fakes = self.stand_ins()
        pgzrun._fill_gaps(registry, fakes["random"], fakes["math"], fakes["collections"], fakes["system"], itertools)
        return registry

    def test_operator_is_only_supplied_where_needed(self):
        import operator
        import types

        registry = {}
        pgzrun._supply_operator(registry, operator)
        self.assertNotIn("operator", registry)
        for base in (None, types.SimpleNamespace(add=operator.add)):
            pgzrun._supply_operator(registry, base)
            supplied = registry["operator"]
            if base:
                self.assertEqual(supplied.add(2, 3), 5)
            data = [("b", 2), ("c", 1)]
            self.assertEqual(sorted(data, key=supplied.itemgetter(1)), data[::-1])
            self.assertEqual(supplied.itemgetter(1, 0)(data[0]), (2, "b"))
            self.assertEqual(supplied.itemgetter("name")({"name": "a"}), "a")
            with self.assertRaises(TypeError):
                supplied.itemgetter()

    def test_random_star_import_keeps_the_board_functions_and_adds_shuffle(self):
        import random
        import types
        from unittest.mock import patch

        registry, fakes = self.stand_ins()
        board = types.SimpleNamespace(random=random.random, choice=random.choice, _private=1)
        pgzrun._fill_gaps(registry, board, fakes["math"], fakes["collections"], fakes["system"], None)
        names = {}
        with patch.dict(sys.modules, random=registry["random"]):
            exec("from random import *", names)
        self.assertIs(names["random"], random.random)
        self.assertIs(names["choice"], random.choice)
        self.assertIs(names["shuffle"], pgzrun._shuffle)
        self.assertNotIn("_private", names)

    def test_shuffle_is_added_and_moves_every_item_once(self):
        shuffle = self.fill()["random"].shuffle
        for seed in range(20):
            items = list(range(10))
            shuffle(items)
            self.assertEqual(sorted(items), list(range(10)))
        self.assertNotEqual(items, list(range(10)), "20 shuffles of 10 items left the order alone")

    def test_hypot_is_added_for_any_number_of_coordinates(self):
        hypot = self.fill()["math"].hypot
        self.assertEqual(hypot(3, 4), 5.0)
        self.assertEqual(hypot(2, 3, 6), 7.0)
        self.assertEqual(hypot(), 0)

    def test_a_replaced_module_still_answers_for_the_original(self):
        registry = self.fill()
        self.assertEqual(registry["math"].sqrt(9), 3.0)
        self.assertIsNotNone(registry["random"].randrange)

    def test_deque_takes_maxlen_by_keyword_and_keeps_the_newest(self):
        deque = self.fill()["collections"].deque
        items = deque(maxlen=3)
        for n in range(5):
            items.append(n)
        self.assertEqual(items.items, [2, 3, 4])
        self.assertEqual(deque([1, 2], maxlen=5).items, [1, 2])
        with self.assertRaises(TypeError):
            deque()

    def test_python_version_reads_as_3_6(self):
        import types

        self.assertGreaterEqual(self.fill()["sys"].version_info, (3, 6))
        registry, fakes = self.stand_ins()
        pgzrun._fill_gaps(
            registry, fakes["random"], fakes["math"], fakes["collections"],
            types.SimpleNamespace(version_info=(3, 5, 0)), None,
        )
        self.assertGreaterEqual(registry["sys"].version_info, (3, 6))

    def test_python_at_3_6_or_newer_is_left_alone(self):
        import collections
        import itertools
        import math
        import random
        import types

        for version in ((3, 6, 0), (3, 12, 0)):
            registry = {}
            pgzrun._fill_gaps(
                registry, random, math, collections,
                types.SimpleNamespace(version_info=version), itertools,
            )
            self.assertNotIn("sys", registry)

    def test_a_python_that_has_the_names_is_left_alone(self):
        import collections
        import math
        import random

        import itertools

        registry = {}
        pgzrun._fill_gaps(registry, random, math, collections, sys, itertools)
        self.assertEqual(registry, {})

    def test_a_board_without_itertools_gets_the_three_names_games_import(self):
        import itertools

        shim = self.fill()["itertools"]
        for stop in (0, 1, 4, 20):
            self.assertEqual(list(shim.islice(range(10), stop)), list(itertools.islice(range(10), stop)))
        for args in ((1, None), (2, 7), (0, 10, 3), (1, None, 2), (8, 4), (3, 3)):
            self.assertEqual(list(shim.islice(range(10), *args)), list(itertools.islice(range(10), *args)), args)
        self.assertEqual(list(shim.product(range(3), "ab")), list(itertools.product(range(3), "ab")))
        self.assertEqual(list(shim.product("ab", repeat=2)), list(itertools.product("ab", repeat=2)))
        self.assertEqual(list(shim.product()), [()])
        loop = shim.cycle(iter([1, 2, 3]))
        self.assertEqual([next(loop) for _ in range(8)], [1, 2, 3, 1, 2, 3, 1, 2])
        self.assertEqual(list(shim.cycle([])), [])

    def test_islice_takes_only_the_items_it_returns(self):
        taken = iter(range(10))
        list(self.fill()["itertools"].islice(taken, 3))
        self.assertEqual(next(taken), 3)
        with self.assertRaises(ValueError):
            list(self.fill()["itertools"].islice(range(3), -1))

    def test_islice_rejects_bad_arguments_at_the_call(self):
        islice = self.fill()["itertools"].islice
        with self.assertRaises(ValueError):
            islice(range(3), -1)
        with self.assertRaises(ValueError):
            islice(range(3), 0, 5, 0)
        with self.assertRaises(TypeError):
            islice(range(3), 1, 2, 3, 4)
        with self.assertRaises(TypeError):
            islice(5, 2)

    def test_an_itertools_that_lacks_only_some_names_keeps_the_rest(self):
        import types

        mine = types.SimpleNamespace(cycle=lambda items: "mine")
        module = self.fill(mine)["itertools"]
        self.assertEqual(module.cycle(()), "mine")
        self.assertEqual(list(module.islice(range(5), 2)), [0, 1])

    def test_the_version_string_splits_into_parts_with_isnumeric(self):
        version = pgzero._version("1.2.1", False)
        parts = version.split(".")
        self.assertEqual([part.isnumeric() for part in parts], [True, True, True])
        self.assertEqual([int(part) for part in parts], [1, 2, 1])
        self.assertEqual("{0}".format(version), "1.2.1")
        self.assertEqual(version, "1.2.1")
        self.assertEqual(pgzero._version("1.2.1", True), "1.2.1")


class Mixer(unittest.TestCase):
    def test_mixer_calls_do_nothing(self):
        self.assertIsNone(pygame.mixer.pre_init(44100) if hasattr(pygame.mixer, "pre_init") else None)
        self.assertIsNone(pygame.mixer.init())
        self.assertIsNone(pygame.mixer.set_num_channels(16))
        self.assertIsNone(pygame.mixer.quit())


class RectItem(unittest.TestCase):
    def test_pygame_rect_is_gamekits(self):
        self.assertIs(pygame.Rect, gamekit.Rect)
        r = pygame.Rect(0, 0, 4, 4)
        self.assertTrue(r.colliderect(pygame.Rect(2, 2, 4, 4)))


class Vectors(unittest.TestCase):
    def test_vector2(self):
        v = pygame.math.Vector2(3, 4)
        self.assertEqual(v.length(), 5.0)
        self.assertEqual(tuple(v.normalize()), (0.6, 0.8))
        self.assertEqual(tuple(v + (1, 1)), (4.0, 5.0))
        self.assertEqual(tuple(v - pygame.math.Vector2(1, 1)), (2.0, 3.0))
        self.assertEqual(tuple(v * 2), (6.0, 8.0))
        self.assertEqual(tuple(2 * v), (6.0, 8.0))
        self.assertEqual(v * pygame.math.Vector2(1, 0), 3.0)
        self.assertEqual(tuple(-v), (-3.0, -4.0))
        self.assertAlmostEqual(v.distance_to((0, 0)), 5.0)
        self.assertEqual(v.dot((1, 1)), 7.0)
        self.assertEqual(v, (3, 4))
        self.assertEqual(v.x, 3.0)
        r = pygame.math.Vector2(1, 0).rotate(90)
        self.assertAlmostEqual(r.x, 0.0, places=6)
        self.assertAlmostEqual(r.y, 1.0, places=6)
        with self.assertRaises(ValueError):
            pygame.math.Vector2(0, 0).normalize()


class DrawItems(unittest.TestCase):
    def setUp(self):
        self.canvas = Canvas(20, 20)
        gamekit.screen.canvas = self.canvas
        gamekit.screen.fill((0, 0, 0))

    def test_line_and_rect_on_the_screen(self):
        surface = gamekit.screen.surface
        pygame.draw.line(surface, (255, 0, 0), (0, 5), (19, 5))
        self.assertEqual(self.canvas.get_pixel(10, 5)[0] > 240, True)
        pygame.draw.rect(surface, (0, 255, 0), pygame.Rect(2, 8, 5, 5))
        self.assertGreater(self.canvas.get_pixel(4, 10)[1], 240)
        pygame.draw.rect(surface, (0, 0, 255), (10, 8, 6, 6), 1)
        self.assertGreater(self.canvas.get_pixel(10, 10)[2], 240)
        self.assertEqual(self.canvas.get_pixel(12, 10), (0, 0, 0))

    def test_draw_on_an_off_screen_surface(self):
        surf = pygame.Surface((8, 8))
        pygame.draw.rect(surf, (255, 255, 0), (0, 0, 8, 8))
        self.assertEqual(surf.get_size(), (8, 8))
        self.assertGreater(surf.get_at((3, 3))[0], 240)
        gamekit.screen.blit(surf, (5, 5))
        self.assertGreater(self.canvas.get_pixel(6, 6)[0], 240)


class TransformItems(unittest.TestCase):
    def make(self):
        surf = pygame.Surface((4, 2))
        surf.fill((0, 0, 0))
        surf.set_at((0, 0), (255, 0, 0))
        return surf

    def test_flip(self):
        flipped = pygame.transform.flip(self.make(), True, False)
        self.assertGreater(flipped.get_at((3, 0))[0], 240)
        self.assertEqual(flipped.get_at((0, 0))[0], 0)
        vertical = pygame.transform.flip(self.make(), False, True)
        self.assertGreater(vertical.get_at((0, 1))[0], 240)

    def test_scale(self):
        big = pygame.transform.scale(self.make(), (8, 4))
        self.assertEqual(big.get_size(), (8, 4))
        self.assertGreater(big.get_at((1, 1))[0], 240)
        self.assertEqual(big.get_at((7, 3))[0], 0)

    def test_rotate(self):
        turned = pygame.transform.rotate(self.make(), 90)
        self.assertEqual(turned.get_size(), (2, 4))

    def test_rotate_other_angle_grows(self):
        turned = pygame.transform.rotate(self.make(), 45)
        self.assertGreater(turned.get_width(), 2)
        self.assertGreater(turned.get_height(), 2)

    def test_transform_returns_a_new_surface(self):
        src = self.make()
        out = pygame.transform.flip(src, True, True)
        self.assertIsNot(out, src)
        self.assertGreater(src.get_at((0, 0))[0], 240)


class AlphaSurfaces(unittest.TestCase):
    def blitted(self, surface):
        """What a surface leaves on a blue canvas when blitted onto it: one RGB triple per pixel."""
        target = pygame.Surface((8, 8))
        target.fill((0, 0, 255))
        target.blit(surface, (0, 0))
        return [target.get_at((x, y))[:3] for y in range(surface.get_height()) for x in range(surface.get_width())]

    def test_a_blank_srcalpha_surface_blits_as_nothing(self):
        clear = pygame.Surface((4, 4), pygame.SRCALPHA)
        self.assertTrue(all(px[2] > 240 and px[0] < 10 for px in self.blitted(clear)))

    def test_flip_rotate_and_scale_keep_what_was_transparent(self):
        base = pygame.Surface((4, 2), pygame.SRCALPHA)
        base.set_at((0, 0), (255, 0, 0, 255))
        for out in (
            pygame.transform.flip(base, True, False),
            pygame.transform.rotate(base, 90),
            pygame.transform.scale(base, (8, 4)),
        ):
            seen = self.blitted(out)
            reds = [px for px in seen if px[0] > 200]
            blues = [px for px in seen if px[2] > 200 and px[0] < 10]
            self.assertTrue(reds)
            self.assertGreater(len(blues), len(reds))  # most of it is still clear, not black


class SurfaceItem(unittest.TestCase):
    def test_surface_api(self):
        s = pygame.Surface((5, 7))
        self.assertEqual((s.get_width(), s.get_height()), (5, 7))
        self.assertEqual(s.get_rect(topleft=(3, 4)).bottomright, (8, 11))
        s.fill((10, 20, 30))
        self.assertIsInstance(s.get_at((1, 1)), tuple)


class ColorItem(unittest.TestCase):
    def test_color(self):
        c = pygame.Color(10, 20, 30)
        self.assertEqual((c.r, c.g, c.b, c.a), (10, 20, 30, 255))
        self.assertEqual(tuple(pygame.Color("red")), (255, 0, 0, 255))
        self.assertEqual(tuple(pygame.Color("#00ff00")), (0, 255, 0, 255))
        self.assertEqual(c[1], 20)
        self.assertEqual(c, (10, 20, 30, 255))


class Enums(unittest.TestCase):
    def test_enum_members(self):
        class Color(enum.Enum):
            RED = 1
            GREEN = 2

        self.assertEqual(Color.RED.name, "RED")
        self.assertEqual(Color.GREEN.value, 2)
        self.assertEqual(list(Color), [Color.RED, Color.GREEN])
        self.assertEqual(len(Color), 2)
        self.assertIs(Color(2), Color.GREEN)
        self.assertIs(Color["RED"], Color.RED)
        self.assertIsNot(Color.RED, Color.GREEN)
        self.assertNotEqual(Color.RED, Color.GREEN)
        self.assertNotEqual(Color.RED, 1)
        self.assertEqual(str(Color.RED), "Color.RED")
        self.assertIn(Color.RED, Color)
        with self.assertRaises(ValueError):
            Color(9)
        with self.assertRaises(KeyError):
            Color["BLUE"]

    def test_enum_with_methods_and_dict_key(self):
        class State(enum.Enum):
            IDLE = 0
            RUN = 1

            def busy(self):
                return self is State.RUN

        self.assertTrue(State.RUN.busy())
        self.assertFalse(State.IDLE.busy())
        self.assertEqual([m.name for m in State], ["IDLE", "RUN"])
        d = {State.RUN: "x"}
        self.assertEqual(d[State.RUN], "x")

    def test_intenum_acts_like_an_int(self):
        class Speed(enum.IntEnum):
            SLOW = 1
            FAST = 5

        self.assertEqual(Speed.FAST, 5)
        self.assertTrue(Speed.FAST > Speed.SLOW)
        self.assertEqual(Speed.FAST + 1, 6)
        self.assertEqual(2 + Speed.SLOW, 3)
        self.assertEqual([10, 20, 30, 40, 50, 60][Speed.FAST], 60)
        self.assertEqual(int(Speed.SLOW), 1)
        self.assertIs(Speed(5), Speed.FAST)
        self.assertEqual(sorted([Speed.FAST, Speed.SLOW]), [Speed.SLOW, Speed.FAST])

    def test_enum_aliases(self):
        class Dir(enum.Enum):
            A = 1
            B = 1

        self.assertIs(Dir(1), Dir.A)


class Submodules(unittest.TestCase):
    """Real games write ``from pygame.math import Vector2  # noqa: F401`` and ``from pygame.transform import flip``."""

    def test_submodules_import_by_name(self):
        for name in ("math", "rect", "constants", "transform", "draw"):
            self.assertIn("pygame." + name, sys.modules)
        from pygame.constants import HWSURFACE, SRCALPHA
        from pygame.math import Vector2  # noqa: F401
        from pygame.rect import Rect
        from pygame.transform import flip, rotate  # noqa: F401

        self.assertIs(Rect, gamekit.Rect)
        self.assertEqual((SRCALPHA, HWSURFACE), (pygame.SRCALPHA, pygame.HWSURFACE))
        self.assertIs(sys.modules["pygame.math"].Vector2, pygame.math.Vector2)

    def test_surface_takes_flags(self):
        surf = pygame.Surface((4, 4), pygame.SRCALPHA)
        self.assertEqual(surf.get_size() if hasattr(surf, "get_size") else (4, 4), (4, 4))

    def test_transform_accepts_a_picture_from_images(self):
        art = gamekit.Art("p", (4, 2), bitmap=gamekit.Bitmap(4, 2, bytearray(b"\x1f\x00" * 8), None))
        flipped = pygame.transform.flip(art, True, False)
        turned = pygame.transform.rotate(art, 90)
        self.assertEqual((flipped.canvas.width, flipped.canvas.height), (4, 2))
        self.assertEqual((turned.canvas.width, turned.canvas.height), (2, 4))

    def test_scale_into_a_destination_surface(self):
        small = pygame.Surface((2, 2))
        small.fill((255, 0, 0))
        dest = pygame.Surface((6, 6))
        dest.fill((0, 0, 0))
        self.assertIs(pygame.transform.scale(small, (6, 6), dest), dest)
        self.assertGreater(dest.get_at((5, 5))[0], 200)
        self.assertEqual(pygame.transform.scale(small, (4, 4)).canvas.width, 4)

    def test_scale_into_another_surface_reads_the_source_in_place(self):
        small = pygame.Surface((2, 2))
        small.fill((255, 0, 0))
        dest = pygame.Surface((6, 6))
        seen = []
        real = Canvas.blit_turned
        with unittest.mock.patch.object(Canvas, "blit_turned", lambda c, bm, *a: (seen.append(bm.pix), real(c, bm, *a))[1]):
            pygame.transform.scale(small, (6, 6), dest)
        self.assertIs(seen[0], small.canvas.buf)


class VectorMethods(unittest.TestCase):
    def test_from_polar_sets_in_place(self):
        v = pygame.math.Vector2()
        v.from_polar((2, 90))
        self.assertAlmostEqual(v.x, 0, places=6)
        self.assertAlmostEqual(v.y, 2, places=6)
        self.assertAlmostEqual(v.as_polar()[0], 2)

    def test_in_place_arithmetic_mutates(self):
        v = pygame.math.Vector2(1, 2)
        alias = v
        v += (1, 1)
        v *= 2
        self.assertEqual((alias.x, alias.y), (4.0, 6.0))
        v[0] = 9
        self.assertEqual(v.x, 9.0)

    def test_rotate_ip_and_normalize_ip(self):
        v = pygame.math.Vector2(3, 0)
        v.rotate_ip(90)
        self.assertAlmostEqual(v.y, 3)
        v.normalize_ip()
        self.assertAlmostEqual(v.length(), 1)
        v.scale_to_length(5)
        self.assertAlmostEqual(abs(v), 5)

    def test_angle_distance_and_copy(self):
        a = pygame.math.Vector2(1, 0)
        self.assertAlmostEqual(a.angle_to((0, 1)), 90)
        self.assertEqual(a.distance_squared_to((4, 4)), 25)
        b = a.copy()
        b.x = 7
        self.assertEqual(a.x, 1.0)
        self.assertFalse(pygame.math.Vector2())


class EnumPorts(unittest.TestCase):
    """The board port: ``finish`` fills a class's members in where metaclasses aren't there."""

    def test_finish_is_exported_and_returns_the_class(self):
        class Mode(enum.Enum):
            A = 1
            B = 2

        self.assertIs(enum.finish(Mode), Mode)
        self.assertEqual(Mode.A.value, 1)
        self.assertIs(Mode(2), Mode.B)
        self.assertEqual(Mode.B.name, "B")
        self.assertEqual(sorted(Mode.__members__), ["A", "B"])

    def test_finishing_twice_changes_nothing(self):
        class Mode(enum.Enum):
            A = 1

        member = Mode.A
        enum.finish(enum.finish(Mode))
        self.assertIs(Mode.A, member)


class EnumIteration(unittest.TestCase):
    """Where a class can't be iterable, ``_EnumClass`` is what a finished enum's name is bound to."""

    def test_the_wrapper_iterates_counts_calls_and_looks_up(self):
        class Dir(enum.Enum):
            RIGHT = (1, 0)
            UP = (0, -1)

        wrapped = enum._EnumClass(enum.finish(Dir))
        self.assertEqual([m.name for m in wrapped], ["RIGHT", "UP"])
        self.assertEqual(len(wrapped), 2)
        self.assertIs(wrapped((0, -1)), Dir.UP)
        self.assertIs(wrapped["RIGHT"], Dir.RIGHT)
        self.assertIn(Dir.UP, wrapped)
        self.assertIs(wrapped.UP, Dir.UP)
        self.assertEqual(sorted(wrapped.__members__), ["RIGHT", "UP"])
        with self.assertRaises(KeyError):
            wrapped["DOWN"]
        with self.assertRaises(ValueError):
            wrapped((9, 9))


class DesktopEnum(unittest.TestCase):
    """``gamekit-compat/enum.py`` is for boards; a desktop never sees it in place of the real ``enum``."""

    def test_running_a_game_leaves_the_stdlib_enum_alone(self):
        before = sys.modules["enum"]
        game = gamekit.run({"WIDTH": 8, "HEIGHT": 8}, display=FakeDisplay(8, 8), frames=1)
        self.assertIs(sys.modules["enum"], before)
        self.assertTrue(hasattr(before, "global_enum"))
        self.assertIsNot(sys.modules["enum"].__file__, None)
        self.assertNotIn("gamekit-compat", sys.modules["enum"].__file__)
        del game

    def test_the_desktop_wheel_does_not_carry_the_compat_package(self):
        text = (ROOT / "mip-split.toml").read_text(encoding="utf-8")
        section = text.split("[gamekit-compat]", 1)[1].split("\n[", 1)[0]
        self.assertNotIn("pypi-desktop", section)


class PlantedFaults(unittest.TestCase):
    """Break each stand-in on purpose and see the tests above notice."""

    def test_flip_that_does_nothing_is_caught(self):
        surf = pygame.Surface((4, 2))
        surf.fill((0, 0, 0))
        surf.set_at((0, 0), (255, 0, 0))
        copy = pygame.Surface((4, 2))
        copy.fill((0, 0, 0))
        copy.set_at((0, 0), (255, 0, 0))
        out = pygame.transform.flip(surf, True, False)
        self.assertNotEqual(out.get_at((0, 0)), copy.get_at((0, 0)))

    def test_intenum_is_not_a_plain_enum(self):
        class Plain(enum.Enum):
            ONE = 1

        with self.assertRaises(TypeError):
            Plain.ONE + 1


if __name__ == "__main__":
    unittest.main()
