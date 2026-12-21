# gamekit-compat

Run a Pygame Zero game on a board or in a browser page without changing it.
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

- `pgzrun`: `go()` starts the loop.
- `pgzero`: `__version__` and the same names gamekit gives a game.
- `pygame`: `mixer.init`, `mixer.quit` and `mixer.set_num_channels` (they do
  nothing), `Rect`, `math.Vector2`, `draw.line`, `draw.rect`,
  `transform.flip`, `transform.rotate`, `transform.scale`, `Surface` and
  `Color`. Nothing else: a game that needs more of pygame needs pygame.
- `enum`: a light `Enum` and `IntEnum` for firmware that has none.

On a desktop you don't need this package: `gamekit.run` supplies `pgzrun` and
`pgzero` itself, and leaves a real pygame alone. Don't put this folder on a
desktop's `sys.path`, because its `enum.py` would hide Python's own.

## Test

```bash
SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy python -m unittest discover -s tests -p "test_gamekit_compat.py" -v
```
