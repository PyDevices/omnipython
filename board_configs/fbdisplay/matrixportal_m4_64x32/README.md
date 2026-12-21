# MatrixPortal M4 with a 64×32 HUB75 panel

The MicroPython and CircuitPython configs were proved on a stand-in.
The [HUB75 regression test](../../../tests/test_hub75_configs.py) loads both
configs and checks their dimensions, RGB565 pixels and `show()` through the
real `FBDisplay` and a mock `rgbmatrix`. It runs on CPython and the Unix
builds of MicroPython and CircuitPython.

Physical panel output, scan timing and brightness are unverified.
