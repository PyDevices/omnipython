# usbdev-device-endpoints

USB device roles for `endpointkit` on MicroPython. Use `endpointkit.batch()`
for one reconnect. With an endpointkit store configured, set
`usbdev.device.endpoints.port.keep_on_start = True` to remember the switch
and active roles across restarts. The switch defaults to off.
See the [USB guide](../../../docs/guides/usb.md#the-board-as-a-usb-device).
