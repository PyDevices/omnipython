# Bluetooth keyboards, mice and gamepads

A board can take a Bluetooth keyboard, mouse or gamepad the way it takes a USB
one: pair it from a picker, choose it, and read it. `endpointkit.providers.bthid` lists them as
`endpointkit` endpoints under `keys`, `pointer` and `gamepad`, beside the USB
ones [`usbdev.host.endpoints`](usb.md#find-whats-plugged-in) lists.

## Pair one from the apps

On a board running the apps, a keyboard, mouse or gamepad in pairing mode
shows up in the Shell's connections picker under its kind, marked as needing
pairing. Tap it to pair and choose it. A chosen keyboard types into the text
field that has the focus, and the on-screen keyboard closes when it does. A
chosen mouse moves a pointer drawn over the screen, and its left button taps.
The Gamepad app reads a chosen gamepad.

A chosen device stays chosen. After a restart, or when it wakes from sleep,
the board connects to it again.

A chosen keyboard and mouse work in every program on the board, not only the
apps: an `appdev.App` adds them as a `Keyboard` and a `Mouse` once `endpointkit.providers.bthid` is
registered ([mice and keyboards on a board](the-app-loop.md#mice-and-keyboards-on-a-board)).

## From your own program

```python
import endpointkit
from endpointkit.providers import bthid

bthid.register(store="/data/bluetooth-hid.json")   # keeps the paired list
endpointkit.refresh("keys")                         # turns the radio on and looks
```

Poll until the keyboard is listed, then pair with it and choose it:

```python
for ep in endpointkit.endpoints("keys"):
    print(ep.id, ep.label, ep.state)      # bt-keys:a1b2c3d4e5f6 Desk keys needs pairing
endpointkit.pair("bt-keys:a1b2c3d4e5f6")
endpointkit.select("keys", "bt-keys:a1b2c3d4e5f6")
while True:
    endpointkit.poll()
    for event in bthid.read("keys"):
        print(event)                      # events.Key, as a USB keyboard gives
```

`endpointkit.providers.bthid.read("pointer")` gives mouse movement, buttons and the wheel, and
`endpointkit.providers.bthid.pad()` gives the chosen gamepad's buttons, axes and hats as they stand.
The [module's docstrings](https://github.com/PyDevices/omnipython/blob/main/packages/endpointkit/endpointkit/providers/bthid.py)
have the rest.

## What each board does

| Where | What it hosts |
|---|---|
| ESP32 firmware with btclassic | Bluetooth Classic devices, one at a time, under `bt-keys`, `bt-pointer` and `bt-gamepad`, and Bluetooth LE ones |
| ESP32-S31 firmware with btclassic | Bluetooth Classic devices, one at a time. Bluetooth LE ones are listed but don't connect yet ([omnipython-builds#825](https://github.com/PyDevices/omnipython-builds/issues/825)) |
| Other boards with Bluetooth LE, on MicroPython | Bluetooth LE devices, several at once, under `ble-keys`, `ble-pointer` and `ble-gamepad` |
| A computer or a browser | Nothing: the operating system pairs them and keeps their reports to itself. They arrive as the computer's own keyboard, mouse and gamepads, which `displaydev.endpoints` lists |

A Classic device takes the board's one HID link, so choosing a second one asks
to stop the first. A keyboard with a touchpad is one device, so it can be
chosen under `keys` and `pointer` together.

A device is listed under the kinds its Class of Device or its advertised
appearance names, and once it has connected, under the kinds its report
descriptor names.
