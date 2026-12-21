# Move your Wi-Fi settings out of secrets.py

A board's Wi-Fi network comes from `settings.toml`, on MicroPython as on
CircuitPython, and OmniPython reads it first. A board that still has only a `secrets.py` in `/` or `/lib` keeps joining for now: the file
is a last resort, imported only when `settings.toml` and the networks the board
remembers haven't joined. The board logs one warning each time it starts, and a
later release stops reading the file, so convert it before then.

## Convert the file

On your computer, with the old file next to you:

```bash
mcuctl convert-secrets secrets.py
mcuctl put settings.toml /settings.toml
```

`convert-secrets` reads the file without running it, writes `settings.toml`
beside it, and prints key names and a count, never a password. It adds to a
`settings.toml` that is already there without touching its lines, and refuses
a key that is already set to something else. Delete the old `secrets.py` from
the board afterwards. mcuctl's
[Move your old secrets file](https://github.com/PyDevices/mcuctl/blob/main/docs/guides/connect-over-wifi.md#move-your-old-secrets-file)
has the details.

To write the file yourself, two lines do it. Quote the password, even when it
is all digits:

```toml
CIRCUITPY_WIFI_SSID = "my-network"
CIRCUITPY_WIFI_PASSWORD = "my-password"
```

## What else changes

| Before | After |
|---|---|
| `secrets.py` with `WIFI_SSID` and `WIFI_PASSWORD` | `settings.toml` with `CIRCUITPY_WIFI_SSID` and `CIRCUITPY_WIFI_PASSWORD` |
| `wifi_manager.connect(module="mysecrets")` | `wifi_manager.connect()`; the argument is gone, so only a file named `secrets` is read, and that only for now |
| `wifi.connect_from_secrets()` | still works, deprecated; call `wifi_manager.connect(setup=False, ntp=True)`, which sets the clock as the old call did. `connect_from_secrets("mysecrets")` raises `ValueError` |
| `endpointkit.providers.wifi.WifiNet(module=...)` | the argument is gone |
| "Save them on this board?" appended to `secrets.py` or `settings.toml` | it remembers the network on the board and never writes `settings.toml` |

A network in `settings.toml` wins over a remembered one with a different
password, as `secrets.py` did. [Wi-Fi](wifi.md#which-networks-it-knows) has the
rest.
