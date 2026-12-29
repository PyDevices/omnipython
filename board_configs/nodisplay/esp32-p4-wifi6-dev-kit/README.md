# Waveshare ESP32-P4-WIFI6-DEV-KIT without a display

For a Dev Kit with revision 3 or later silicon and an ESP32-C6 companion,
download the 16 MB `ESP32_GENERIC_P4-C6_WIFI` image from
[OmniPython firmware 2026.12.29.2](https://github.com/PyDevices/omnipython-builds/releases/tag/firmware-2026.12.29.2).
This OmniPython build supports the board package's SDMMC drive and power settings.

```bash
mcuctl firmware download --source omnipython --interpreter micropython \
  --version firmware-2026.12.29.2 --board ESP32_GENERIC_P4 --variant C6_WIFI
```

Install `esp32-p4-wifi6-dev-kit` version 0.2.0 or later from
`https://lib.omnipython.org/untested` for a headless setup.

The generic image needs the board package to set SDMMC drive strength 1
and GPIO45 card power recovery. The same package works with the
`ESP32_GENERIC_P4-WIFI6_DEV_KIT_H2` compatibility image, which has these
settings built in.

With no USB route saved, the port marked **USB** on the generic image
provides full-speed USB Serial/JTAG (`303a:1001`) on GPIO24/25. After an
upgrade from H2 CDC (`303a:4001`), select the newly discovered serial port.
Use the CH343 UART for recovery if a saved route makes the USB connector
inaccessible. For a custom build with the USB device wired to header P6,
the Builds repo also provides the local `WIFI6_DEV_KIT` variant.

The generic image places the 6,400 KiB filesystem at `0x9c0000`.
Copy out your files before upgrading from firmware that put it at
`0x930000`.
