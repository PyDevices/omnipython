# Feather ESP32-S3 with a 64×32 HUB75 panel

The MicroPython and CircuitPython configs were proved on a stand-in.
The [HUB75 regression test](../../../tests/test_hub75_configs.py) loads both
configs and checks their dimensions, RGB565 pixels and `show()` through the
real `FBDisplay` and a mock `rgbmatrix`. It runs on CPython and the Unix
builds of MicroPython and CircuitPython.

Physical panel output, scan timing and brightness are unverified.

On MicroPython, `board_config` provides `i2c`, `battery`, `wlan`, `ble`, `pixels` and
`boot_button` when you first access each role. The [peripheral regression](../../../tests/test_hub75_feather_roles.py)
checks lazy initialization, pin assignments and role caching with stand-ins.
I²C transactions, Wi-Fi and BLE traffic, NeoPixel output and BOOT button reads
are unverified on hardware.

The NeoPixel serves as the startup status light. Set `OMNIPYTHON_STATUS_LIGHT=0`
before importing the board config to leave it off. The red LED shares GPIO13
with the HUB75 clock, so that pin is reserved for the panel.

The Feather has a MAX17048 at I²C address `0x36` or an LC709203F at `0x0B`,
depending on the board revision. Both configs have a `battery` role that
probes both addresses with the STEMMA QT power on and uses the matching
driver: the MicroPython config the `max17048` or `lc709203f` driver from
this package, the CircuitPython config `adafruit_max1704x` or
`adafruit_lc709203f`. It gives `voltage` and `percent` (0 to 100), both `None`
when the cell reads below 2.5 V, and `charging` on the MAX17048 only: the
LC709203F can't tell, so its gauge has no `charging`. The MicroPython role sets
the LC709203F up for a 500 mAh pack. A charger that holds the pin near 4.2 V
with no cell fitted still reads as a battery. The role raises `RuntimeError`
when neither chip answers. The regressions
([MicroPython](../../../tests/test_hub75_feather_mp_battery.py),
[CircuitPython](../../../tests/test_hub75_feather_cp_battery.py)) run it against
a stand-in bus; no board with this gauge has run it.

Adafruit's guide to the [LC709203F battery monitor](https://learn.adafruit.com/adafruit-esp32-s3-feather/battery-monitor-lc709203f)
says that on the ESP32-S3 a fault in CircuitPython's I²C leaves the LC709203F
unreadable. Boards made from about February 2023 have the MAX17048, which
isn't affected; an older board's gauge may not read on CircuitPython. The
MicroPython driver doesn't go through CircuitPython's I²C, but it hasn't read
an LC709203F on a real board either. See the
[Adafruit Feather pinout](https://learn.adafruit.com/adafruit-esp32-s3-feather/pinouts)
to identify your revision.

The native framebuffer path was also proved on a stand-in using ESP32-S3
emulation and the [OmniPython firmware 0.10.0rc6 images](https://github.com/PyDevices/omnipython-builds/releases/tag/firmware-0.10.0rc6).
The generic S3 MicroPython image and the Qualia S3 CircuitPython image
both read back the drawn pixels, returned from `show()` and deinitialized
the native matrix. The CircuitPython run supplied Feather ESP32-S3 pin aliases.
