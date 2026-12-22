# usbdev-device-endpoints

USB device roles for `endpointkit` on MicroPython. Use `endpointkit.batch()`
for one reconnect. To save active roles for the next start, set
`usbdev.device.endpoints.port.keep_on_start = True` before saving choices.
See the [USB guide](../../../docs/guides/usb.md#the-board-as-a-usb-device).
