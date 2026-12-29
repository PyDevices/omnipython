# Waveshare ESP32-P4-WIFI6 with LT8912B HDMI

For the Pico-sized board with revision 3 silicon, an ESP32-C6 companion
and an LT8912B DSI-to-HDMI adapter, use the
`ESP32_GENERIC_P4-WIFI6_DEV_KIT_H2` compatibility image.
The release image uses the 16 MB build layout and keeps the filesystem at
`0x9c0000` on this board's 32 MB flash. For a local build, you can also
use `--variant WIFI6_DEV_KIT_H2 --flash 32MB`. Copy out your files before
upgrading from firmware that put the filesystem at `0x930000`.

The USB-C connector on this board connects to the CH343 UART. The
native full-speed pair on GPIO24/25 is on the header.
