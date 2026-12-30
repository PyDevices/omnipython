# gamekit

Write `draw()` and `update()`, and get a game. gamekit follows the shape of
Pygame Zero: your script gets `Actor`, `screen`, `keyboard`, `clock`, `sounds`
and the rest without importing them, and it runs on a board with a framebuffer
screen and on a desktop. Your game's `WIDTH` and `HEIGHT`
are scaled to the screen it finds and centred with black bars, so one script
fits a 320x240 panel and a 1280x800 one.

On Linux and Windows, install with CPython 3.11 or later:

```sh
pip install omnipython-desktop
```

This includes gamekit, its desktop display and audio support. The `gamekit`
project on PyPI is unrelated. macOS support is planned.

`gamekit.run("game.py")` supplies `pgzrun`, `pgzero` and gamekit's small
`pygame` on desktop CPython. The stand-in covers calls such as
`pygame.transform.flip` and `pygame.draw.rect`. It omits `pygame.font`,
`pygame.image`, `pygame.event` and `pygame.mixer.Sound`.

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

## Choose the game size

Pass `size="display"` to `gamekit.run()` or `Game()` to use the dimensions
of the display you pass in, the display from `board_config`, or the display
that `displaydev.auto` opens. The desktop board config reads
`OMNIPYTHON_WIDTH` and `OMNIPYTHON_HEIGHT`. When gamekit opens a window
to read its size, it opens before the script can set `TITLE`.

Pass `size=(width, height)` to choose the game's dimensions. Both forms
make `WIDTH` and `HEIGHT` available before the script runs, so you can place
top-level actors using those names. Any dimensions the script assigns take
precedence. Omit `size` to use the script's dimensions or the Pygame Zero
defaults of 800 by 600.

## Size a picture

Put pictures in `images/`, sounds in `sounds/` and tracks in `music/` beside
the script. Use `Actor("ball", width=64)` to draw it 64 game pixels wide.
Set `ball.width` or `ball.height` later to resize it while keeping its
proportions. An SVG is rasterized at the size it has in the game's canvas, so
resizing it doesn't blur it. If there is no `ball.svg`, a `ball.png`, `ball.jpg`
(or `.jpeg`) or `ball.bmp` is used instead. PNG files can be plain or
interlaced, and BMP files can have 8, 24 or 32 bits a pixel. JPEG needs the
`jpegio` module in your firmware.

On an ESP32-P4 with the `pixelops` module, a game smaller than the screen draws at its own
size and the finished frame is enlarged in one step, which is faster than
drawing at the screen's size. An SVG is then drawn at the game's size, not the screen's,
and the accelerator softens the edge between two colours a little.
The screen clear and the copy of the shown picture into the back buffer use the
accelerator too. Elsewhere the same game draws at the screen's size, as before.

## Show the controls before play

Set `CONTROLS` at the top level of your game script to show its `TITLE` and
a two-column list of controls and actions before play. Keep labels short
so they fit on small screens.

```python
TITLE = "Meteor Patrol"
CONTROLS = [("Arrows", "Move"), ("Space", "Fire")]
```

A key or gamepad button press, click or tap dismisses the card. The game receives input
from the next event poll. With `touch=True`, the card also says that
touches act as the arrows and space. Omit `CONTROLS` to start straight
away. Pygame Zero ignores this extra global.

With `frames=`, the automatic loop counts only game frames after the card.
The card waits for input, and a quit event can close it. If your display
has no `get_events()` method, the board has no `touch_read`, and you pass no
`events` callback, play starts immediately. To test the card on a headless
run, supply a dismissal or quit event.

With `start_loop=False`, the card appears on the first call to `game.step()`
if an event source is available. Your host decides how many times to step
and can feed input through `game.handle_event()`. `game.frames` counts the
game frames it presents.

## Map gamepad buttons

Buttons 0 to 3 press Space by default. The hats and first stick press the arrow
keys. Pass your own button bindings to `run()` or `Game()`. For example, if
your pad reports Back as button 6, you can send Escape to the game's key hooks.

```python
from gamekit import GamepadMap, keys, run

pad = GamepadMap(buttons={0: keys.SPACE, 6: keys.ESCAPE})
game = run("game.py", gamepad=pad, start_loop=False)
```

Pass `gamepad=None` to disable pad-to-key mapping. A pad button can still
dismiss the controls card.

When your host detects a disconnection, call `game.gamepad.drop(instance_id)`
on the active map. It returns a `(code, False)` pair for each key released by
that disconnection. For each pair, pass a key-up event to
`game.handle_event(inputevents.Key(inputevents.KEYUP, "", code, 0, 0, None))`
so the keyboard state and the game's key-up hook receive the release.

## Finish a game from your own loop

When you use `start_loop=False`, call `game.close()` in a `finally` block around
your loop. It stops audio, releases the audio output and clears the game's drawing
and resource caches so you can start another game in the same interpreter. The
automatic loop closes the game for you. You can call `close()` again safely.

A display you pass in or get from `board_config` stays open for the next game.
A desktop window opened by gamekit closes with the game.

## Choose the game's audio output

Pass `audio_out=` to `gamekit.run()` or `Game()` to use the audio device your
host chose. Gamekit calls your factory with an `AudioFormat` the first time the
game needs audio, including from code at the top of the game script. Return an
`AudioOut`. If your factory advertises `capability.rates`, gamekit chooses a
mixer rate from those rates.

```python
from functools import partial

import gamekit
from audiodev.auto import audio_out

open_speakers = partial(audio_out, device="Speakers (USB)")
game = gamekit.run("game.py", audio_out=open_speakers)
if game.audio_error is not None:
    print(game.audio_error)
```

If opening fails, the game plays silently and the read-only `game.audio_error`
holds the exception, even after the game closes. The next game tries again.
Gamekit services the returned output each frame and stops and closes it when
the game closes. If your host keeps the output open or services it itself, return
a wrapper with a no-op `close()` or `service()`, respectively.

## What you get

- `Actor`, `Rect`, `ZRect`, `screen` and `screen.draw` (line, rect,
  filled_rect, circle, filled_circle, text, textbox), `images`.
- `keyboard`, `keys`, `mouse`, with a gamepad's buttons, hat and sticks mapped
  to the arrows and space. When you pass no `events` callback and the display
  has no `get_events()`, the primary touch from `board_config.touch_read` acts
  as the left mouse button at the corresponding game position. Pass
  `touch=True` to `gamekit.run` and touches work as arrows and space too.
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

How the loop runs your logic is gamekit's own choice; Pygame Zero calls `update`
once a frame. An `update()` that takes no argument is taken to count its motion
in 60 Hz steps, as a game written for Pygame Zero at 60 frames a second does, so
it keeps its speed when the board draws fewer frames. The loop calls it 60 times
a second whatever the frame rate, and draws once per frame. If `update` itself
takes longer than 1/60 second, the loop runs fewer steps instead of falling
behind, so the game slows down only when the board can't keep up. An
`update(dt)` is called once a frame with the seconds since the previous one, to
move by elapsed time. Pass `fixed60=True` or `fixed60=False` to `run()` to
force either way.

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

- Use 44100 Hz mono or stereo Ogg and MP3 files for sounds and music. Mono
  plays through both channels. WAV files can be any rate. A speaker that
  can't run at 44100 Hz gets the nearest rate it offers, and gamekit converts
  every sound to it.
- Without a named font in `fonts/`, text uses the built-in 8x8 font scaled up.
- Drawing a large, rotated picture in pure Python takes a while on a small
  board; draw it at the size you need.

On a board, install [gamekit-compat](../gamekit-compat/README.md) to run
Pygame Zero scripts that import `pgzrun` or `pygame`. Measured frame times
and free memory on ESP32-P4, ESP32-S31, and ESP32-S3 boards are in
[gamekit on ESP32 boards](../../docs/how-it-works/gamekit-on-boards.md).

## Ogg on an ESP32

ESP32 firmware leaves out `audiovorbis`, the Ogg Vorbis decoder, unless you ask
for it. Build your firmware with `--modules all,audiovorbis`, or add it to a
running board ([choose modules](https://github.com/PyDevices/omnipython-builds/blob/main/docs/guides/choose-modules.md)):

```python
import omip as mip

mip.install("audiovorbis")
```

Without it, the first `.ogg` you play on a board with a speaker raises
`ImportError`, which ends the game unless your script catches it. A sound looks
for `.wav` before `.ogg`, but music looks for `.ogg` first, so remove the Ogg
file if you ship a WAV or MP3 track instead.

## Longer music buffers

When the interpreter thread feeds PCM to the pump, a looping Ogg or MP3 is
decoded about 200 ms ahead. If slow frames or storage break up your music,
and the board has RAM to spare, ask for more before you start it:

```python
from gamekit.audio import engine

engine.loop_buffer_ms = 2000
music.play("theme")
```

Each second of 44.1 kHz stereo takes about 176 KB. Values of 200 or less keep
the usual buffer, and the setting lasts for later games in the same session.
When the pump's native Vorbis worker decodes an Ogg, it uses a fixed 64 KiB
PCM ring. Short loops use the interpreter-fed ring so the worker cannot
run out of data between game frames.

## Test

```bash
SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy python -m unittest discover -s tests -p "test_gamekit.py" -v
```
