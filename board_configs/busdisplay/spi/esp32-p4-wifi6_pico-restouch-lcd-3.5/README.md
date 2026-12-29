# Waveshare ESP32-P4-WIFI6 with a Pico-ResTouch-LCD-3.5

A board config for Waveshare's Pico-sized ESP32-P4-WIFI6 with the
Pico-ResTouch-LCD-3.5 on its header: a 480x320 ILI9488 screen with
resistive touch and a microSD slot. The board itself brings a MIPI-CSI
camera connector, an ES8311 codec with a microphone and speaker connector,
a microSD slot and an ESP32-C6 for Wi-Fi and Bluetooth.

Use the `ESP32_GENERIC_P4-WIFI6_DEV_KIT_H2` compatibility image for
this Pico-sized board with revision 3 silicon and an ESP32-C6 companion.
The release image uses the 16 MB build layout and keeps the filesystem at
`0x9c0000` on this board's 32 MB flash. For a local build, you can also
use `--variant WIFI6_DEV_KIT_H2 --flash 32MB`. Copy out your files before
upgrading from firmware that put the filesystem at `0x930000`.

It also runs on micropython.org's own `ESP32_GENERIC_P4` firmware, the `C6_WIFI` variant, with
[omnipython-stock](../../../../packages/omnipython-stock). On stock firmware
the screen, Wi-Fi, the microSD slot, the microphone and `pcm_out` work;
the camera and `audio_out` need OmniPython firmware.

## Before you power it

The ResTouch's touch controller and microSD slot read back on GP12, which is
this board's I2C clock. The config reads touch there only while the screen is
being touched, on the display's own clock and data pins, and holds the touch
controller deselected otherwise so the camera and codec keep the line. The
ResTouch's microSD slot isn't used.

The backlight, GP13, is the board's I2C data line. Nothing drives it, so the
backlight is always on. The reset, GP15, is header pin 20, which
`WIFI6_DEV_KIT_H2` firmware uses as the USB device's D+; the driver resets the
panel by command instead.

Touch is calibrated for the landscape orientation the config uses, and has
been tried on OmniPython firmware. If taps land off, the Touch app says which
numbers to change in `board_config.py`.

## Install

On OmniPython firmware:

```python
import omip

omip.install("github:PyDevices/omnipython/board_configs/busdisplay/spi/esp32-p4-wifi6_pico-restouch-lcd-3.5")
```

On stock firmware, install omnipython-stock first, then the same line:

```python
import omip

omip.install("github:PyDevices/omnipython/packages/omnipython-stock")
omip.install("github:PyDevices/omnipython/board_configs/busdisplay/spi/esp32-p4-wifi6_pico-restouch-lcd-3.5")
```

## What it provides

| Role | What it is |
|---|---|
| `display_drv` | the 480x320 screen, 16-bit, landscape |
| `touch`, `touch_read` | the XPT2046 resistive touch, one finger |
| `pcm_out(format=None)`, `audio_out` | the ES8311, 24 kHz 16-bit mono; or a stacked Pico-Audio, 48 kHz 16-bit stereo |
| `pcm_in(format=None)` | the board's microphone through the ES8311, 24 kHz 16-bit mono |
| `camera` | the camera on the CSI connector, through `camera_sensors` and `cameraio` |
| `sdcard` | the board's own microSD slot as `machine.SDCard`; mount it yourself |
| `i2c` | the I2C bus the camera and the ES8311 share |
| `boot_button` | the BOOT button, low when pressed |
| `usb_device`, `wlan`, `ble` | the USB device, and Wi-Fi and Bluetooth through the C6 |

Not provided: the ResTouch's microSD slot, which shares the I2C clock.

## Check it on your board

These lines, one at a time on the REPL, check each part:

```python
import board_config as b
b.display_drv.fill(0xF800)              # the screen goes red
b.touch_read()                          # ((x, y),) with a finger on it, else ()
b.i2c.scan()                            # [24, ...]: the ES8311, and a camera if one is fitted
mic = b.pcm_in(); mic.open(); buf = bytearray(4800); mic.readinto(buf); mic.close()
```
