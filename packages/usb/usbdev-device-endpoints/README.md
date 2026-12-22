# usbdev-device-endpoints

USB device roles for `endpointkit` on MicroPython. Group selections in
`endpointkit.batch()` to reconnect the port once with the chosen roles.
The board's USB serial port stays in the new configuration.

USB roles start off by default. Set `usbdev.device.endpoints.port.keep_on_start`
to `True` before saving choices in a registry store to bring back the active
roles at the next start.

See the [USB guide](../../../docs/guides/usb.md#the-board-as-a-usb-device).
