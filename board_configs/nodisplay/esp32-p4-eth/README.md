# Waveshare ESP32-P4-ETH without a display

For an ETH board with revision 3 or later silicon and no companion radio,
download the 16 MB `ESP32_GENERIC_P4` image from
[OmniPython firmware 2026.12.29.2](https://github.com/PyDevices/omnipython-builds/releases/tag/firmware-2026.12.29.2).

```bash
mcuctl firmware download --source omnipython --interpreter micropython \
  --version firmware-2026.12.29.2 --board ESP32_GENERIC_P4
```

Install the headless board package from the untested index.

```python
import omip
omip.install("esp32-p4-eth", index="https://lib.omnipython.org/untested")
```

With an empty saved USB setting, the generic image starts TinyUSB on the
high-speed controller. This package leaves the saved route alone. On the
bench, a local config with an explicit `full-phy0` selection and an NVS
writer saved that route across reset. Full-speed enumeration remains
unverified.
