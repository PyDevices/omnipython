# Teensy 4.1 with a 64×32 HUB75 panel

Wire the Teensy to the RGB Matrix FeatherWing's HUB75 signals through an
adapter using the map below. Both interpreter configs use these Teensy pins.

| HUB75 signal | Teensy 4.1 pin |
|---|---|
| R1, G1, B1 | A0, A1, A2 |
| R2, G2, B2 | A3, A4, A5 |
| A, B, C, D | D6, D9, D10, D11 |
| CLK, LAT, OE | A6 (D20), D0, D1 |

Connect the grounds and provide panel power as required by the panel and
FeatherWing. A0–A6 are GPIO_AD_B1 pins in the [MicroPython](https://github.com/micropython/micropython/blob/master/ports/mimxrt/boards/TEENSY41/pins.csv)
and [CircuitPython](https://github.com/adafruit/circuitpython/blob/main/ports/mimxrt10xx/boards/teensy41/pins.c)
board definitions. RGB and clock share a GPIO port as required by
[Protomatter](https://github.com/adafruit/Adafruit_Protomatter/blob/master/src/core.c).

The MicroPython and CircuitPython configs were exercised on a stand-in.
The [HUB75 regression test](../../../tests/test_hub75_configs.py) loads both
configs and checks their dimensions, RGB565 pixels and `show()` through the
real `FBDisplay` and a mock `rgbmatrix`. It runs on CPython and the Unix
builds of MicroPython and CircuitPython.

Physical panel output, electrical timing, scanout, brightness, and clock,
latch and RGB pad captures remain unverified.
