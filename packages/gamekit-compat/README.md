# gamekit-compat

Run a Pygame Zero game on a board or a desktop without changing it.
Installing this beside [gamekit](../gamekit/README.md) lets a script say
`import pgzrun`, `import pgzero` and a small slice of `import pygame`, and
`from enum import Enum`, and get gamekit's versions.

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
  A name your program already has is left alone.
- `pgzero`: `__version__` and the same names gamekit gives a game.
- `pygame`: `mixer.init`, `mixer.quit` and `mixer.set_num_channels` (they do
  nothing), `Rect`, `math.Vector2`, `draw.line`, `draw.rect`,
  `transform.flip`, `transform.rotate`, `transform.scale`, `Surface` and
  `Color`. Nothing else: a game that needs more of pygame needs pygame.
- `enum`: a light `Enum`, `IntEnum` and `finish` for firmware that has none.
  See "Enum on a board" below.

On a desktop you don't need this package: `gamekit.run` supplies `pgzrun` and
`pgzero` itself, and leaves a real pygame alone. Don't put this folder on a
desktop's `sys.path`, because its `enum.py` would hide Python's own.

## Enum on a board

MicroPython and CircuitPython can't build a class from a metaclass, so the
`Enum` here needs one extra line. Put `@finish` above each enum class:

```python
from enum import Enum, finish


@finish
class State(Enum):
    MENU = 1
    PLAY = 2
```

Where the interpreter does support metaclasses, `finish` does nothing and the
class works as usual, so the same script runs on a desktop too.

What works on MicroPython and CircuitPython: `State.MENU`, `.name`, `.value`,
`State(2)`, `State(1) is State.MENU`, `State.__members__`, comparing and
doing arithmetic with an `IntEnum`, and using a member as a dict key.

What doesn't, because it needs a metaclass: iterating (`list(State)`),
`len(State)`, `member in State` and `State["MENU"]`. Loop over
`State.__members__` instead. A class that isn't finished raises a `TypeError`
the first time you call it, naming `@finish`.

## Test

```bash
SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy python -m unittest discover -s tests -p "test_gamekit_compat.py" -v
```
