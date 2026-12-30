# Waveshare ESP32-P4-WIFI6-Touch-LCD-4B

For a Panel with pre-revision-3 silicon and an ESP32-C6 companion,
use `ESP32_GENERIC_P4-PRE_REV3_C6_WIFI` with the 32 MB flash
layout. The firmware keeps a 22,784 KiB filesystem at `0x9c0000`.
Copy out your files before upgrading from firmware that put the
filesystem at `0x930000`.

Install `esp32-p4-wifi6-touch-lcd-4b` for MIPI-DSI FBDisplay,
touch, and ES8311 audio input and output.
