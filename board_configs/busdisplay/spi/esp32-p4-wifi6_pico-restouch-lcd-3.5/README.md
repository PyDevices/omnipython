# Waveshare ESP32-P4-WIFI6 with a Pico-ResTouch-LCD-3.5

A board config for Waveshare's Pico-sized ESP32-P4-WIFI6 with the
Pico-ResTouch-LCD-3.5 on its header: a 480x320 ILI9488 screen with
resistive touch and a microSD slot. The board itself brings a MIPI-CSI
camera connector, an ES8311 codec with a microphone and speaker connector,
a microSD slot and an ESP32-C6 for Wi-Fi and Bluetooth.

It runs on OmniPython firmware, the `WIFI6_DEV_KIT_H2` variant with
`--flash 32MB` from
[omnipython-builds' boards table](https://github.com/PyDevices/omnipython-builds/blob/main/docs/reference/boards.md),
and on micropython.org's own `ESP32_GENERIC_P4` firmware, the `C6_WIFI` variant, with
[omnipython-stock](../../../../packages/omnipython-stock). On stock firmware
the screen, Wi-Fi, the microSD slot, the microphone and `pcm_out` work;
the camera and `audio_out` need OmniPython firmware.

## Before you power it

The ResTouch's touch controller and microSD slot read back on GP12, which is
this board's I2C clock, so neither is driven here: the screen is write-only.
Its backlight pin, GP13, is the board's I2C data line. If the camera and the
microphone stop answering with the ResTouch fitted, the backlight circuit is
holding that line low; leave that one pin unconnected.

Its reset, GP15, is header pin 20, which `WIFI6_DEV_KIT_H2` firmware uses as
the USB device's D+. The driver resets the panel by command instead.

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
| `pcm_out(format=None)`, `audio_out` | the ES8311, 24 kHz 16-bit mono; or a stacked Pico-Audio, 48 kHz 16-bit stereo |
| `pcm_in(format=None)` | the board's microphone through the ES8311, 24 kHz 16-bit mono |
| `camera` | the camera on the CSI connector, through `camera_sensors` and `cameraif` |
| `sdcard` | the board's own microSD slot as `machine.SDCard`; mount it yourself |
| `i2c` | the I2C bus the camera and the ES8311 share |
| `boot_button` | the BOOT button, low when pressed |
| `usb_device`, `wlan`, `ble` | the USB device, and Wi-Fi and Bluetooth through the C6 |

Not provided: the ResTouch's touch and its microSD slot, for the reason above.

## Check it on your board

These lines, one at a time on the REPL, check each part:

```python
import board_config as b
b.display_drv.fill(0xF800)              # the screen goes red
b.i2c.scan()                            # [24, ...]: the ES8311, and a camera if one is fitted
mic = b.pcm_in(); mic.open(); buf = bytearray(4800); mic.readinto(buf); mic.close()
```
