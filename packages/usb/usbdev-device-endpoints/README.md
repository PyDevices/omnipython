# USB device endpoints

Offer the board's keyboard, mouse, gamepad, storage, network, camera or sound
card to a USB host. Call `endpointkit.find_device("usb:local")` to see the
services on the board's **USB port**.

Use `endpointkit.batch()` for one reconnect. With an endpointkit store
configured, set `usbdev.device.endpoints.port.keep_on_start = True` to remember
the switch and active roles across restarts. The switch defaults to off.
See the [USB guide](../../../docs/guides/usb.md#the-board-as-a-usb-device).

## CircuitPython

CircuitPython fixes the board's USB roles in `boot.py` and applies a change
only after a reset. `usbdev.device.cpboot` writes the part of `boot.py` that
turns on the roles you ticked at each start (`cpboot.install()`), and takes it
out again (`cpboot.remove()`). `cpboot.writable()` says whether the board can
save at all: a program can't write `boot.py` while the computer has the
CIRCUITPY drive writable.
