# gamekit-compat

Run a Pygame Zero game on a board with little or no change
(enum classes need one decorator on a board). Installing this beside
[gamekit](../gamekit/README.md) lets a script say `import pgzrun`,
`import pgzero` and a small slice of `import pygame`, and `from enum import Enum`,
and get gamekit's versions.

```python
import pgzrun

WIDTH = 400
HEIGHT = 300


def draw():
    screen.fill("black")
    screen.draw.text("Hello", center=(200, 150))


pgzrun.go()
```

```python
import gamekit

gamekit.run("game.py")
```

## What is in it

- `pgzrun`: `go()` starts the loop. Importing it also makes the names a
  Pygame Zero script uses (`Rect`, `Actor`, `screen`, `keyboard`, `clock` and
  the rest) available to the whole program, so a script can use `Rect(...)`
  at the top of the file, before `pgzrun.go()`, as it does with Pygame Zero.
  A name your program already has is left alone. On MicroPython it also adds
  what Pygame Zero games call and the firmware lacks: `random.shuffle`,
  `math.hypot`, `collections.deque(maxlen=...)`, `itertools.islice`,
  `itertools.product` and `itertools.cycle`, a Python version of 3.6 for
  the games that check it, and `isnumeric` on the parts of `pgzero.__version__`.
- `pgzero`: `__version__` and the same names gamekit gives a game (`from pgzero.builtins import *` is not provided; use `from pgzero import ...` or the names `pgzrun` injects).
- `pygame`: `mixer.init`, `mixer.quit` and `mixer.set_num_channels` (they do
  nothing), `Rect`, `math.Vector2`, `draw.line`, `draw.rect`,
  `transform.flip`, `transform.rotate`, `transform.scale`, `Surface` and
  `Color`. Nothing else: a game that needs more of pygame needs pygame.
  `Surface(..., SRCALPHA)` starts transparent and supports opaque drawing and
  full-surface `fill(color)` with alpha; translucent partial `fill(color, rect)`,
  `draw.rect`, and soft-edged blits onto an `SRCALPHA` surface darken their
  translucent pixels rather than compositing full RGBA.
- `enum`: a light `Enum`, `IntEnum` and `finish` for firmware that has none.
  See "Enum on a board" below.

On desktop CPython, [install gamekit with pip](../gamekit/README.md).
`gamekit.run` supplies `pgzrun`, `pgzero` and the small `pygame` itself.
The `audio_out=` option for `gamekit.run()` selects the output for gamekit's
`sounds`, `music` and `tone`. Use those names to play audio with gamekit-compat.
Keep this folder off the desktop's `sys.path` so Python can find its own
`enum`.

Setting an actor's `width` or `height` in gamekit resizes the picture and
its hit box together, keeping the picture's proportions. In Pygame Zero
these assignments resize only the hit box.

## Enum on a board

MicroPython and CircuitPython can't build a class from a metaclass, so the
`Enum` here needs one extra line. Put `@finish` above each enum class; to keep
the same script runnable on a desktop (where Python's own `enum` has no
`finish`), fall back to a no-op decorator:

```python
from enum import Enum

try:
    from enum import finish
except ImportError:
    def finish(cls):
        return cls


@finish
class State(Enum):
    MENU = 1
    PLAY = 2
```

What works on MicroPython and CircuitPython: `State.MENU`, `.name`, `.value`,
`State(2)`, `State(1) is State.MENU`, `State.__members__`, comparing and
doing arithmetic with an `IntEnum`, and using a member as a dict key.

What doesn't, because it needs a metaclass: iterating (`list(State)`),
`len(State)`, `member in State` and `State["MENU"]`. Loop over
`State.__members__` instead, unless the game runs through `gamekit.run`: it
finishes each top-level `Enum` class it loads and makes those work as well, so
a script needs no `@finish`, and a bare `@finish` above a class does the same there. `State` is then a wrapper and not a class, so
`isinstance(x, State)` raises a `TypeError` on MicroPython, and `type(x) is State`
or `type(x) == State` is now quietly `False`. A class that isn't finished raises a `TypeError`
the first time you call it, naming `@finish`.

## In a browser

In a Pyodide page `pgzrun.go()` returns at once and the page draws the frames,
so a script that ends with `pgzrun.go()` doesn't freeze the tab. How to give
it a canvas is in [gamekit](../gamekit/README.md#in-a-browser).

## Test

```bash
SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy python -m unittest discover -s tests -p "test_gamekit_compat.py" -v
```
