# MatrixPortal S3 with a 64×64 HUB75 panel

The MicroPython and CircuitPython configs were proved on a stand-in.
The [HUB75 regression test](../../../tests/test_hub75_configs.py) loads both
configs and checks their dimensions, RGB565 pixels and `show()` through the
real `FBDisplay` and a mock `rgbmatrix`. It runs on CPython and the Unix
builds of MicroPython and CircuitPython.

Physical panel output, scan timing and brightness are unverified.

The MicroPython native framebuffer path was also proved on a stand-in
using the [OmniPython 0.10.0rc6 generic S3 image](https://github.com/PyDevices/omnipython-builds/releases/tag/firmware-0.10.0rc6)
in an ESP32-S3 emulator. The config read back the drawn pixels, returned
from `show()` and deinitialized the native matrix.
