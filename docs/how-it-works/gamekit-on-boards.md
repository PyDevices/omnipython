# gamekit on ESP32 boards

The same `gamekit` script runs on a desktop, in a browser, and on a
microcontroller with a framebuffer screen. Frame rates change with the
firmware, the screen and the game, so each number here says where it was
measured.

## ESP32-P4 at 1280x720

These were measured on an ESP32-P4 (Waveshare ESP32-P4-Pico) driving an LT8912B
HDMI adapter at 1280x720, 60 Hz, with a double-buffered display. You get the
changes below with `gamekit` newer than OmniPython 0.10.0. A game swaps frames
with the panel's refresh, so its frame rate tends to step through 60, 30 and 20.

### Moving sprites

A game of 32x32 see-through sprites with a score label, all moving. The first
column is `gamekit` from OmniPython 0.10.0, which draws and enlarges on the CPU.

| Game size | Sprites | 0.10.0 | With the accelerator | Accelerator and newer `pygraphics` |
|---|---|---|---|---|
| 1280x720 | 20 | 20 fps | 30 fps | 59 fps |
| 1280x720 | 100 | 10 fps | 14 fps | 30 fps |
| 400x240 | 20 | 9 fps | 30 fps | 41 fps |
| 400x240 | 100 | 3 fps | 14 fps | 30 fps |

- **The accelerator** (`pixelops`) clears the screen, copies the picture on
  show into the next frame (40.6 ms on the CPU, 22.9 ms on the accelerator at
  1280x720), and enlarges a game that is smaller than the screen. A 400x240
  game draws 96,000 pixels a frame instead of 864,000.
- **Batched drawing** hands a frame's sprites, lines, rectangles, circles and
  text to `pygraphics` in one call. It needs `FrameBuffer.blit_batch`, which
  `pygraphics` 0.4.0 and earlier don't have, so you build `pygraphics` from
  source to get it. Without it, `gamekit` draws one shape at a time. The last
  column has that build's faster sprite drawing as well as the batching.

With batched drawing, shape-heavy games gain too. At 800x600, a lunar-lander
scene of 59 terrain lines, 8 ship lines, 40 circles and 2 rectangles ran at
29 fps (20 fps one at a time), and 24 fps with the ship turning. A grid of 1,271
lines with 20 sprites ran at 6.5 fps (2.3 fps one at a time). Forty text
labels stayed near 6 fps either way: their cost is mostly the Python work for
each call.

### Game speed

`gamekit` calls `update()` once for each frame it draws. An `update()` with no
arguments counts its motion in 60 Hz steps, so `gamekit` runs as many steps as
the time since the last frame allows (`fixed60`), then draws once. In Boing,
from Code the Classics, one step takes about 17 ms: the automatic setting gave
48 to 51 updates a second at 7 frames a second, and `fixed60=False` gave 14 of
each. A slower `update()` gets fewer steps, so the game slows down instead of
falling further behind. `update(dt)` always runs once a frame.

### Sound

The speaker is fed while the panel shows the finished frame, so feeding it adds
less to the frame. In Boing with sound and one update a frame, this took the
rate from 13.8 to 14.8 fps, and frames that took five or more refreshes fell from
15% to 4%. Ogg files need [a decoder in your
firmware](https://github.com/PyDevices/omnipython/blob/main/packages/gamekit/README.md#ogg-on-an-esp32).

Build ESP32-P4 firmware with `audiovorbis` to enable background Ogg Vorbis
decoding. Use `audiodev.pump.available("Decode")` to check whether the running
firmware supports it. With a seekable source, Gamekit reads compressed bytes
on the interpreter thread and a worker on the audio pump's core decodes them.
Keep the source file open until the player releases it.

The worker handles looping. Gamekit uses interpreter-fed PCM if the worker is
unavailable, the file cannot be borrowed, or the worker cannot buffer enough
audio at startup. Very short loops use the same PCM path. `loop_buffer_ms`
sets the size of the interpreter-fed buffer for loops.

## Three boards, one matched run

These come from one matched test run on three Waveshare boards with
double-buffered displays, each running MicroPython with OmniPython and
`pygraphics` 0.3.1rc3, and `gamekit` plus `gamekit-compat` installed as `.mpy`
files. They predate the ESP32-P4 changes above. Times are the median over every
frame, including `update()`, `draw()`, and the buffer flip.

| | ESP32-P4 | ESP32-S31 | ESP32-S3 |
|---|---|---|---|
| Board | ESP32-P4-WIFI6-Touch-LCD-4B (before chip rev 3) | ESP32-S31-Touch-LCD-4.3C | ESP32-S3-Touch-LCD-7 |
| Screen | 720 x 720, MIPI-DSI | 800 x 480, RGB | 800 x 480, RGB |
| Memory free after `import board_config` | 26.7 MB | 13.9 MB | 5.5 MB |
| 20 sprites and text, still (60 frames) | 75 ms, 13 fps | 117 ms, 8.5 fps | 176 ms, 5.7 fps |
| 20 sprites and text, moving (60 frames) | 375 ms, 2.7 fps (mean 449 ms) | 117 ms, 8.5 fps | 176 ms, 5.7 fps |
| Rotated SVG, drawn with `blit_blend` (45 frames) | 9.9 ms, 101 fps | 14.8 ms, 68 fps | 22.7 ms, 44 fps |
| `pymunk`, 50 balls, one `space.step(1/60)` | 10.6 ms | 11.9 ms | 15.4 ms |
| `flappybird.py` (60 frames) | 794 ms, 1.3 fps | 527 ms, 1.9 fps | 645 ms, 1.6 fps |

- **20 sprites and text:** measured on a 400 x 240 game. On the P4, moving
  sprites trigger garbage-collection pauses across the 26.7 MB heap, pushing
  the frame time to 375 ms median (449 ms mean). On the S31 and S3, moving
  matches still (117 ms and 176 ms) because `gamekit` redraws and flips the
  full canvas every frame regardless of motion.
- **Rotated SVG:** decoded once, then rotated and scaled per frame with
  `pygraphics.FrameBuffer.blit_blend` (2.9, 4.5, and 7.7 ms for the blit itself
  on the P4, S31, and S3).
- **`pymunk`:** the times in the table come from firmware that compiled
  Chipmunk2D in double precision, which overflowed the P4 main task's 16 KB
  stack at about 30 bodies. Firmware built from omnipython-builds
  [#1052](https://github.com/PyDevices/omnipython-builds/pull/1052) on compiles
  it in single precision: on the P4, 50 balls take 0.66 ms per step, and 100
  balls (1.53 ms) or 200 (3.6 ms) step on the main task with no thread.
- **`flappybird.py`:** the first frame decodes and scales all game images and
  took 25 s (P4), 32 s (S31), and 44 s (S3); the 60 frames in the table follow
  that first frame.
