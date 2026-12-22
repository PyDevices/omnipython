# USB device endpoints

Offer the board's keyboard, mouse, gamepad, storage, network, camera or sound
card to a USB host. Call `endpointkit.find_device("usb:local")` to see the
services on the board's **USB port**.

Use `endpointkit.batch()` for one reconnect. With an endpointkit store
configured, set `usbdev.device.endpoints.port.keep_on_start = True` to remember
the switch and active roles across restarts. The switch defaults to off.
See the [USB guide](../../../docs/guides/usb.md#the-board-as-a-usb-device).
