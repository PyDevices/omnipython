# Drivers

Hardware helpers for [OmniPython](https://github.com/PyDevices/omnipython)
board configs. Each one is a package named by its module, listed in
[`drivers.toml`](drivers.toml) with its version and the other drivers it
needs, and a board's `manifest.py` requires the ones it uses. Adding or fixing
one: [CONTRIBUTING.md](../CONTRIBUTING.md).

Two chips are left to micropython-lib's drivers, so a board requires those
packages instead: `sdcard` (SPI SD cards) and `bmi270` (the CoreS3's IMU).
[`storage/sdcard_nrf.py`](storage/sdcard_nrf.py) is upstream's `sdcard` with a fix for the nRF52, whose
SPI sends only from RAM; it has its own name so it can't shadow upstream's.

| Path | Role |
|------|------|
| [`storage/sdcard_nrf.py`](storage/sdcard_nrf.py) | SPI SD block device for the nRF52 (micropython-lib's `sdcard`, sending from RAM) |
| [`imu/qmi8658.py`](imu/qmi8658.py) | 6-axis IMU |
| [`imu/lis3dh.py`](imu/lis3dh.py) | ST LIS3DH accelerometer (PyGamer / PyBadge) |
| [`env/ahtx0.py`](env/ahtx0.py) | AHT10/AHT20 humidity + temperature |
| [`env/bmp280.py`](env/bmp280.py) | BMP280 pressure + temperature ([dafvid/micropython-bmp280](https://github.com/dafvid/micropython-bmp280)) |
| [`env/dps310.py`](env/dps310.py) | DPS310 pressure (hPa) + temperature (the FunHouse barometer) |
| [`led/dotstar.py`](led/dotstar.py) | APA102 / DotStar ([mattytrentini/micropython-dotstar](https://github.com/mattytrentini/micropython-dotstar)) |
| [`codec/es8311.py`](codec/es8311.py) | ES8311 DAC/ADC init for I2S |
| [`codec/es7210.py`](codec/es7210.py) | Minimal ES7210 ADC init for I2S mics (`profile="m5"` for CoreS3/Tab5) |
| [`codec/aw88298.py`](codec/aw88298.py) | AW88298 smart amp init (CoreS3) |
| [`codec/es8388.py`](codec/es8388.py) | ES8388 DAC init (Tab5) |
| [`codec/es8389.py`](codec/es8389.py) | ES8389 DAC and ADC for I2S: speaker out and two mics, clocked from BCLK (ESP32-S31-Touch-LCD-4.3C) |
| [`power/battery_adc.py`](power/battery_adc.py) | ADC + divider → volts |
| [`power/bq27220.py`](power/bq27220.py) | TI BQ27220 fuel gauge: voltage, current, charge and battery state |
| [`power/max17048.py`](power/max17048.py) | Analog Devices MAX17048 fuel gauge: voltage, percent and charging (Adafruit Feather ESP32-S3) |
| [`power/lc709203f.py`](power/lc709203f.py) | onsemi LC709203F fuel gauge: voltage and percent, with the pack size set at setup (older Adafruit Feather ESP32-S3) |
| [`rtc/pcf8563.py`](rtc/pcf8563.py) | NXP PCF8563 / BM8563 real-time clock with alarm and countdown, MicroPython and CircuitPython |
| [`rtc/pcf85063.py`](rtc/pcf85063.py) | NXP PCF85063A real-time clock with alarm and countdown, the PCF8563 driver's API |
| [`power/axp2101.py`](power/axp2101.py) | X-Powers AXP2101 PMU: rails, battery and charger, power key (T-Watch S3) |
| [`imu/bma423.py`](imu/bma423.py) | Bosch BMA423 / BMA456 accelerometer; step counter, taps and wrist-wear wake on the BMA423 |
| [`imu/bma423_config.py`](imu/bma423_config.py) | Bosch's BMA423 feature-engine firmware (BSD-3-Clause), loaded by `bma423.load_features()` |
| [`radio/sx1262.py`](radio/sx1262.py) | Semtech SX1262 LoRa transceiver: configure, send, receive, channel activity |
| [`ir/ir_nec.py`](ir/ir_nec.py) | NEC infrared remote codes over an IR LED (`esp32.RMT` or `pulseio.PulseOut`) |
| [`haptic/drv2605.py`](haptic/drv2605.py) | TI DRV2605 haptic motor driver |
| [`camera/camera_sensors.py`](camera/camera_sensors.py) | Opens whichever camera is fitted: the firmware's own sensors, then each described one installed (P4 board configs' `camera()` use it) |
| [`camera/imx219.py`](camera/imx219.py) | Sony IMX219 (Raspberry Pi Camera v2) described for `cameraio.Camera(sensor=...)`: modes, controls and tuning |
| [`bus/rs485.py`](bus/rs485.py) | UART (+ optional DE) |
| [`bus/canbus.py`](bus/canbus.py) | Opens a `canio.CAN` from GPIO numbers on MicroPython or CircuitPython |
| [`bus/onewire.py`](bus/onewire.py) | MicroPython 1-Wire API on CircuitPython |
| [`bus/machine.py`](bus/machine.py) | `machine.Pin`, `I2C`, `SPI`, `Encoder`, `Counter`, `TouchPad` and `WDT` on CircuitPython or Blinka |
| `bus/`, `touch/`, `display/`, `io_expander/`, `input/`, `joystick/` | Existing display/touch/bus helpers |

Use `machine.SDCard` for SDMMC/SDIO slots; use micropython-lib's `sdcard` for SPI CS paths.

## On CircuitPython

The chip drivers here are written for MicroPython's `machine`. Put
[`bus/machine.py`](bus/machine.py) and [`bus/machinei2c.py`](bus/machinei2c.py)
in a CircuitPython board's `lib` folder and they import and run there too,
built the same way:

```python
from machine import I2C, Pin
from axp2101 import AXP2101

pmu = AXP2101(I2C(0, scl=Pin(11), sda=Pin(10)))
print(pmu.battery_status)
```

On a T-Watch S3 that prints the battery's state, such as `full`. You get
`Pin`, `I2C` and `SPI`. CircuitPython has no pin interrupts, so leave a
driver's interrupt pin out and it polls. On MicroPython the same file hands
back the built-in `machine`.

## On a PC

The same drivers run in desktop Python on Windows and Linux, talking to real
chips through a USB bridge: an RP2040 board running the open-source
[u2if](https://github.com/execuc/u2if) firmware, which
[Adafruit Blinka](https://github.com/adafruit/Adafruit_Blinka) drives.
`bus/machine.py` builds `Pin`, `I2C` and `SPI` on Blinka there, so a script
reads the chip as it would on a board:

```python
from machine import I2C, Pin
from pcf8563 import PCF8563

rtc = PCF8563(I2C(0, sda=Pin(24), scl=Pin(25)))
print(rtc.datetime())
```

On a QT Py RP2040 with a Seeed Round Display, that prints the display's clock,
such as `(2026, 12, 2, 2, 17, 12, 34, 0)`. To set it up:

1. Hold the board's BOOT button while you plug it in, and copy u2if's `.uf2`
   for your board (`u2if_qtpy_v0.6.0.uf2` for a QT Py RP2040, `u2if_feather`,
   `u2if_itsybitsy`, `u2if_qt2040_trinkey`, or `u2if_pico_i2s` for a Pico)
   from [its releases](https://github.com/execuc/u2if/releases) onto the
   drive that appears. u2if can't restart into that drive itself, so use the
   BOOT button again to put other firmware back.
2. `pip install adafruit-blinka hidapi`, and set `BLINKA_U2IF=1` in the
   environment.
3. Put `bus/machine.py`, `bus/machinei2c.py` and the chip's driver beside
   your script. A driver that imports `micropython` also needs
   `pip install omnipython-desktop`.

On Linux, let your user open the bridge with a udev rule, such as
`/etc/udev/rules.d/99-u2if.rules` holding
`SUBSYSTEMS=="usb", ATTRS{idVendor}=="239a", ATTRS{idProduct}=="00f7", MODE="0666"`
(the QT Py's ID; a Pico's is `cafe:4005`). Under WSL, attach the board with
`usbipd attach --wsl` and also set `RP2040_U2IF_RESET_DELAY=-1`: Blinka
restarts the bridge when it opens it, and the restarted board comes back on
Windows, not in WSL.

A pin number is the bridge's GPIO, so `Pin(24)` is GP24, and each bus works
only on the pins u2if gives it: on a QT Py, I2C on GP24 and GP25 (the SDA and
SCL pads) or GP22 and GP23 (the STEMMA QT port), and SPI on GP6, GP3 and GP4.
Blinka uses the first bridge it finds, so plug in one at a time. Every
transfer is a USB round trip, a few milliseconds each: fine for a sensor or a
clock, slow for a display, where filling a 240x240 screen takes about 20
seconds. There are no pin interrupts, as on CircuitPython.

The audio backends aren't drivers here: they're in [`lib/audiodev/`](../lib/audiodev/),
with the desktop bindings they use in [`utils/_sdl2.py`](../utils/_sdl2.py) (SDL2) and
[`utils/uwin32.py`](../utils/uwin32.py) (Win32/WASAPI). They subclass the `audiodev` bases and carry host-specific workarounds
that are easy to undo by accident — read the
[`audiodev` README](../lib/audiodev/README.md) before changing them.
