# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Drive a PyUSB device with the usb.host packages, on a computer.

The usb.host packages (``usbdev.host.dfu``, ``usbdev.host.hid``, ``usbdev.host.mtp``,
``usbdev.host.cdc``, ``usbdev.host.msc``) are written against a board's
``usb.core``. On a computer ``usb.core`` is PyUSB's, and each package wraps
the device it is given in `Device`, which makes the calls a board's
``usb.core`` has on top of PyUSB:

- ``configuration_descriptor()``, the active configuration's bytes, rebuilt
  from what libusb has already read, so matching a device doesn't open it.
- ``ctrl_transfer()`` and ``read()`` into any writable buffer (a bytearray or
  a memoryview slice, not only an ``array``), returning the count.
- ``read(..., raise_on_timeout=False)``, and a timeout of 0 or None that
  waits for data, as on a board.
- On Linux, the kernel's driver (``usbhid``, ``cdc_acm``, ``usb-storage``)
  is detached from an interface before it is used and given back by
  ``close()``.

You don't import this module yourself: ``Dfu(usb.core.find(...))`` and the
rest take a PyUSB device as they are.
"""

import array
import errno

import usb.core
import usb.util

_TYPE_MASK = 0x60
_TYPE_VENDOR = 0x40
_RECIPIENT_MASK = 0x1F
_RECIPIENT_INTERFACE = 1
_SET_INTERFACE = 0x0B
_GET_DESCRIPTOR = 6
_WAIT_SLICE_MS = 250


def _kernel_driver_active(dev, interface):
    # Linux is where a kernel driver is detached. Where libusb can't ask,
    # it raises rather than answering False.
    try:
        return dev.is_kernel_driver_active(interface)
    except (NotImplementedError, usb.core.USBError):
        return False


def _put(out, desc, fields):
    out += bytes(fields[:2])
    for value, size in fields[2:]:
        out += value.to_bytes(size, "little")
    out += bytes(desc.extra_descriptors)


class Device:
    """A PyUSB device, with the calls of a board's ``usb.core`` Device.

    Every other attribute (``idVendor``, ``product``, ``speed`` and the
    rest) is PyUSB's own.

    Args:
        dev: A device from PyUSB's ``usb.core.find``.
    """

    def __init__(self, dev):
        self._dev = dev
        self._config = None
        self._held = set()          # interfaces this object claimed
        self._detached = set()      # interfaces whose kernel driver it took

    def __getattr__(self, name):
        return getattr(self._dev, name)

    def __repr__(self):
        return "<Device %04x:%04x>" % (self._dev.idVendor, self._dev.idProduct)

    # -- descriptors

    def _active(self):
        configs = list(self._dev)
        if len(configs) > 1:
            value = self._dev.get_active_configuration().bConfigurationValue
            for cfg in configs:
                if cfg.bConfigurationValue == value:
                    return cfg
        return configs[0]

    def configuration_descriptor(self):
        """The active configuration descriptor, every byte of it, class
        descriptors included."""
        if self._config is None:
            cfg = self._active()
            body = bytearray()
            for intf in cfg.interfaces():
                _put(body, intf, (intf.bLength, intf.bDescriptorType, (intf.bInterfaceNumber, 1),
                                  (intf.bAlternateSetting, 1), (intf.bNumEndpoints, 1), (intf.bInterfaceClass, 1),
                                  (intf.bInterfaceSubClass, 1), (intf.bInterfaceProtocol, 1), (intf.iInterface, 1)))
                for ep in intf.endpoints():
                    fields = [ep.bLength, ep.bDescriptorType, (ep.bEndpointAddress, 1), (ep.bmAttributes, 1),
                              (ep.wMaxPacketSize, 2), (ep.bInterval, 1)]
                    if ep.bLength >= 9:
                        fields += [(ep.bRefresh, 1), (ep.bSynchAddress, 1)]
                    _put(body, ep, fields)
            head = bytearray()
            total = cfg.bLength + len(cfg.extra_descriptors) + len(body)
            _put(head, cfg, (cfg.bLength, cfg.bDescriptorType, (total, 2), (cfg.bNumInterfaces, 1),
                             (cfg.bConfigurationValue, 1), (cfg.iConfiguration, 1), (cfg.bmAttributes, 1),
                             (cfg.bMaxPower, 1)))
            self._config = bytes(head + body)
        return self._config

    def _device_desc(self):
        d = self._dev
        out = bytearray((d.bLength, d.bDescriptorType))
        for value, size in ((d.bcdUSB, 2), (d.bDeviceClass, 1), (d.bDeviceSubClass, 1), (d.bDeviceProtocol, 1),
                            (d.bMaxPacketSize0, 1), (d.idVendor, 2), (d.idProduct, 2), (d.bcdDevice, 2),
                            (d.iManufacturer, 1), (d.iProduct, 1), (d.iSerialNumber, 1),
                            (d.bNumConfigurations, 1)):
            out += value.to_bytes(size, "little")
        return bytes(out)

    # -- configuration and interfaces

    def set_configuration(self, configuration=None):
        """Configure the device, unless it already runs that configuration.

        The operating system configures a device when it is plugged in, and
        on Linux setting it again fails while kernel drivers hold its other
        interfaces, so the usual call changes nothing."""
        try:
            now = self._dev.get_active_configuration().bConfigurationValue
        except usb.core.USBError:
            now = None
        if now is not None and configuration in (None, now):
            return
        self._dev.set_configuration(configuration)

    def set_interface_altsetting(self, interface=0, alternate_setting=0):
        self._claim(interface)
        self._dev.set_interface_altsetting(interface, alternate_setting)

    def is_kernel_driver_active(self, interface):
        return _kernel_driver_active(self._dev, interface)

    def detach_kernel_driver(self, interface):
        if _kernel_driver_active(self._dev, interface):
            self._dev.detach_kernel_driver(interface)
            self._detached.add(interface)

    def attach_kernel_driver(self, interface):
        self._release(interface)

    def _claim(self, interface):
        if interface in self._held:
            return
        self.detach_kernel_driver(interface)
        usb.util.claim_interface(self._dev, interface)
        self._held.add(interface)

    def _release(self, interface):
        if interface in self._held:
            self._held.discard(interface)
            usb.util.release_interface(self._dev, interface)
        if interface in self._detached:
            self._detached.discard(interface)
            try:
                self._dev.attach_kernel_driver(interface)
            except usb.core.USBError:
                pass    # unplugged, or the driver came back on its own

    def _release_all(self):
        # Every interface first, then the drivers: cdc_acm takes a serial
        # port's two interfaces together, and can't while either is held.
        for interface in list(self._held):
            self._held.discard(interface)
            usb.util.release_interface(self._dev, interface)
        for interface in list(self._detached):
            self._release(interface)
        usb.util.dispose_resources(self._dev)

    def _interface_of(self, endpoint):
        cfg = self.configuration_descriptor()
        i, itf = cfg[0], None
        while i + 2 <= len(cfg) and cfg[i] >= 2:
            if cfg[i + 1] == 4:
                itf = cfg[i + 2]
            elif cfg[i + 1] == 5 and cfg[i + 2] == endpoint:
                return itf
            i += cfg[i]
        raise usb.core.USBError("no endpoint 0x%02x" % endpoint, None, errno.ENOENT)

    # -- transfers

    def ctrl_transfer(self, bmRequestType, bRequest, wValue=0, wIndex=0, data_or_wLength=None, timeout=None):
        """A control transfer, as on a board: for a request to the host (IN),
        pass a buffer to read into and get the count, or a length and get an
        array of what came. For one to the device, pass the data, or
        nothing."""
        to_interface = (bmRequestType & _RECIPIENT_MASK == _RECIPIENT_INTERFACE
                        and bmRequestType & _TYPE_MASK != _TYPE_VENDOR)
        interface = wIndex & 0xFF
        if bmRequestType == 0x01 and bRequest == _SET_INTERFACE:
            # Through libusb, so it knows the alternate's endpoints too.
            self.set_interface_altsetting(wIndex, wValue)
            return 0
        if to_interface and interface not in self._held and bRequest == _GET_DESCRIPTOR and bmRequestType & 0x80:
            # A descriptor read while matching (a HID report descriptor)
            # borrows the interface from its kernel driver and gives it back.
            took = _kernel_driver_active(self._dev, interface)
            if took:
                self._dev.detach_kernel_driver(interface)
            try:
                return self._ctrl(bmRequestType, bRequest, wValue, wIndex, data_or_wLength, timeout)
            finally:
                usb.util.release_interface(self._dev, interface)
                if took:
                    self._dev.attach_kernel_driver(interface)
        if to_interface:
            self._claim(interface)
        return self._ctrl(bmRequestType, bRequest, wValue, wIndex, data_or_wLength, timeout)

    def _ctrl(self, bmRequestType, bRequest, wValue, wIndex, data, timeout):
        if bmRequestType & 0x80 and data is not None and not isinstance(data, int):
            if isinstance(data, array.array) and data.typecode == "B":
                return self._dev.ctrl_transfer(bmRequestType, bRequest, wValue, wIndex, data, timeout)
            got = self._dev.ctrl_transfer(bmRequestType, bRequest, wValue, wIndex, len(data), timeout)
            memoryview(data)[:len(got)] = got.tobytes()
            return len(got)
        return self._dev.ctrl_transfer(bmRequestType, bRequest, wValue, wIndex, data, timeout)

    def write(self, endpoint, data, timeout=None):
        """Send data to a bulk or interrupt OUT endpoint; returns the count.
        A timeout of None or 0 waits as long as it takes."""
        self._claim(self._interface_of(endpoint))
        return self._dev.write(endpoint, data, timeout or 0)

    def read(self, endpoint, size_or_buffer, timeout=None, *, raise_on_timeout=True):
        """Read from a bulk or interrupt IN endpoint, as a board's
        ``usb.core`` does: into a buffer, giving the count, or up to a size,
        giving an array. A timeout of None or 0 waits for data, a quarter
        second at a time so Ctrl-C still works. With
        ``raise_on_timeout=False`` a timeout returns 0, and a negative
        timeout looks once and doesn't wait.

        A read that times out cancels its transfer here, as libusb does, so
        a packet arriving just as the timeout passes can be lost."""
        self._claim(self._interface_of(endpoint))
        into = isinstance(size_or_buffer, int)
        size = size_or_buffer if into else len(size_or_buffer)
        if timeout is not None and timeout < 0:
            if raise_on_timeout:
                raise ValueError("a negative timeout needs raise_on_timeout=False")
            timeout = 1
        while True:
            try:
                got = self._dev.read(endpoint, size, timeout or _WAIT_SLICE_MS)
                break
            except usb.core.USBTimeoutError:
                if not timeout:
                    continue
                if raise_on_timeout:
                    raise
                return 0 if not into else array.array("B")
        if into:
            return got
        memoryview(size_or_buffer)[:len(got)] = got.tobytes()
        return len(got)
