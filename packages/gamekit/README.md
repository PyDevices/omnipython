# gamekit

Write `draw()` and `update()`, and get a game. gamekit follows the shape of
Pygame Zero: your script gets `Actor`, `screen`, `keyboard`, `clock`, `sounds`
and the rest without importing them, and it runs on a board with a framebuffer
screen and on a desktop. Your game's `WIDTH` and `HEIGHT`
are scaled to the screen it finds and centred with black bars, so one script
fits a 320x240 panel and a 1280x800 one.

```python
# game.py
WIDTH = 320
HEIGHT = 240

ball = Actor("ball", pos=(160, 120))
speed = 90


def draw():
    screen.fill("navy")
    ball.draw()
    screen.draw.text("Arrows move the ball", midtop=(160, 8), fontsize=18, color="white")


def update(dt):
    if keyboard.left:
        ball.x -= speed * dt
    if keyboard.right:
        ball.x += speed * dt


def on_mouse_down(pos):
    ball.pos = pos
```

```python
import gamekit

gamekit.run("game.py")
```

Put pictures in `images/`, sounds in `sounds/` and tracks in `music/` beside
the script. An `images/ball.svg` is drawn at the screen's own size, so it stays
sharp whatever the screen is; if there is no SVG, a `ball.png`, `ball.jpg`
(or `.jpeg`) or `ball.bmp` is used instead. PNG files can be plain or
interlaced, and BMP files can have 8, 24 or 32 bits a pixel. JPEG needs the
`jpegio` module in your firmware.

## What you get

- `Actor`, `Rect`, `ZRect`, `screen` and `screen.draw` (line, rect,
  filled_rect, circle, filled_circle, text, textbox), `images`.
- `keyboard`, `keys`, `mouse`, with a gamepad's buttons, hat and sticks mapped
  to the arrows and space. Pass `touch=True` to `gamekit.run` and touches work
  as arrows and space too.
- `keymods` (`keymods.SHIFT`, `keymods.CTRL`, ...), and `on_key_down(key, mod)`
  and `on_key_up(key, mod)` receive the modifier keys held.
- `Actor.anchor` reads or changes the point `pos` names; the picture moves
  around it.
- `clock`, `animate` and its tweens, `sounds`, `music`, `tone`, `storage`.
- Hooks `draw`, `update`, `on_key_down`, `on_key_up`, `on_mouse_down`,
  `on_mouse_up`, `on_mouse_move` and `on_music_end`. Arguments are matched by
  name, so `on_mouse_down(pos)` and `on_mouse_down(button, pos)` both work.

`sound.play(loops)` plays a sound once for `0`, three times for `2`, and
until you call `stop()` for `-1`. Stopping one sound never silences another.
`music.pause()` stops the track where it is and `music.unpause()` carries on
from there; an Ogg or MP3 can't seek, so it starts over.

`update()` with no argument is called in fixed 1/60 second steps; `update(dt)`
gets the seconds since the last frame.

## In a browser

A game runs in a [Pyodide](https://pyodide.org) page without blocking it.
`gamekit.run()` and `pgzrun.go()` return as soon as the game is set up, and
the page's own loop draws each frame, so buttons, other scripts and the tab
stay responsive. Give it the page's canvas:

```python
import gamekit
from displaydev.pyscriptdisplay import PSDisplay

display = PSDisplay("screen", 400, 708)  # the id of a <canvas>
game = gamekit.run("flappybird.py", display=display)
```

The game keeps running after `run()` returns, so `game.running` is `True`
until it ends. Set it to `False`, or call `exit()` in the script, to stop it;
the names it shared with the script are taken back then. Images and sounds
must be in Pyodide's file system, and PNG files need the `pillow` package.

## Limits

- Ogg and MP3 music must already be 44100 Hz stereo. WAV files can be any rate.
- Without a named font in `fonts/`, text uses the built-in 8x8 font scaled up.
- Drawing a large, rotated picture in pure Python takes a while on a small
  board; draw it at the size you need.

Games written for Pygame Zero that import `pgzrun` or a bit of `pygame` run
too: see [gamekit-compat](../gamekit-compat/README.md).

## How it runs on ESP32 boards

You can run the same script on a microcontroller. These numbers come from one
script and one test run on three Waveshare boards with double-buffered
framebuffer screens. Each board runs MicroPython with OmniPython and
pygraphics 0.3.1rc3, with `gamekit` and `gamekit-compat` copied over as `.mpy`
files. Times are the median over every frame, including `update()`, `draw()`
and the buffer flip.

| | ESP32-P4 | ESP32-S31 | ESP32-S3 |
|---|---|---|---|
| Board | ESP32-P4-WIFI6-Touch-LCD-4B (a P4 before chip revision 3) | ESP32-S31-Touch-LCD-4.3C | ESP32-S3-Touch-LCD-7 |
| Screen | 720 x 720, MIPI-DSI | 800 x 480 | 800 x 480, RGB |
| Memory free after `import board_config` | 26.7 MB | 13.9 MB | 5.5 MB |
| 20 sprites and text, still (60 frames) | 75 ms, 13 fps | 117 ms, 8.5 fps | 176 ms, 5.7 fps |
| 20 sprites and text, moving (60 frames) | 375 ms, 2.7 fps (mean 449 ms) | 117 ms, 8.5 fps | 176 ms, 5.7 fps |
| Rotated SVG, drawn with `blit_blend` (45 frames) | 9.9 ms, 101 fps | 14.8 ms, 68 fps | 22.7 ms, 44 fps |
| `pymunk`, 50 balls, one `space.step(1/60)` | 10.6 ms | 11.9 ms | 15.4 ms |
| `flappybird.py` (60 frames) | 794 ms, 1.3 fps | 527 ms, 1.9 fps | 645 ms, 1.6 fps |

- The sprite rows use 20 sprites on a 400 x 240 game. The P4 has a very large
  heap, so a garbage-collection pause lands on most frames when sprites move.
  Read its mean, not its median.
- The rotated SVG is decoded once and then turned and scaled with
  `blit_blend`, which takes 2.9, 4.5 and 7.7 ms on the three boards.
- On the P4, run `pymunk` with more than about 20 bodies in a thread with a
  64 KB stack: the main task's stack is too small and faults.
- The first `flappybird.py` frame loads and scales the images and took 25 to
  44 s. The 60 frames in the table are the ones after it.

These come from one board of each kind and change with the firmware.

## Test

```bash
SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy python -m unittest discover -s tests -p "test_gamekit.py" -v
```
