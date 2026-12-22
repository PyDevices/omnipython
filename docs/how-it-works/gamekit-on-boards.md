# gamekit on ESP32 boards

The same `gamekit` script runs on a desktop, in a browser, and on a
microcontroller with a framebuffer screen. These numbers come from one matched
test run on three Waveshare boards with double-buffered displays, each running
MicroPython with OmniPython and `pygraphics` 0.3.1rc3, and `gamekit` plus
`gamekit-compat` installed as `.mpy` files. Times are the median over every
frame, including `update()`, `draw()`, and the buffer flip, and change with the
firmware.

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
