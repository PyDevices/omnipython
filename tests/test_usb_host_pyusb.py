# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""The usb.host packages must drive a PyUSB device on a computer.

utils/_usb_pyusb.py wraps a PyUSB device in the calls a board's usb.core
Device makes. The fake here behaves as PyUSB 1.3 does where the packages
differ from it: an IN control transfer or a read hands back a new array (it
never fills a bytearray or a memoryview it's given), a timeout raises
USBTimeoutError, and on Linux an interface held by a kernel driver can't be
claimed until the driver is detached. Its descriptors are parsed from real
bytes the way libusb groups them, so the rebuilt configuration descriptor
can be compared with the bytes it came from.
"""

import array
import pathlib
import sys
import types
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]

# Other test modules install their own usb packages under these names.
for _name in [m for m in sys.modules if m == "usb" or m.startswith("usb.") or m == "_usb_pyusb"]:
    del sys.modules[_name]


class USBError(IOError):
    def __init__(self, strerror, error_code=None, errno=None):
        IOError.__init__(self, errno, strerror)


class USBTimeoutError(USBError):
    pass


core = types.ModuleType("usb.core")
core.USBError = USBError
core.USBTimeoutError = USBTimeoutError
util = types.ModuleType("usb.util")
util.claim_interface = lambda dev, itf: dev.claim(itf)
util.release_interface = lambda dev, itf: dev.release(itf)
util.dispose_resources = lambda dev: dev.log.append(("dispose",))
usb = types.ModuleType("usb")
usb.__path__ = []
usb.core = core
usb.util = util
sys.modules["usb"] = usb
for _name in [m for m in sys.modules if m == "usbdev" or m.startswith("usbdev.")]:
    del sys.modules[_name]
usbdev = types.ModuleType("usbdev")
usbdev.__path__ = []
usbdev_host = types.ModuleType("usbdev.host")
usbdev_host.__path__ = [str(ROOT / "packages" / "usb" / name / "usbdev" / "host") for name in ("usbdev-host-dfu", "usbdev-host-hid")]
usbdev.host = usbdev_host
sys.modules.update({"usbdev": usbdev, "usbdev.host": usbdev_host})
sys.modules["usb.core"] = core
sys.modules["usb.util"] = util
sys.path.insert(0, str(ROOT / "utils"))

import _usb_pyusb  # noqa: E402
from usbdev.host.dfu import Dfu  # noqa: E402
from usbdev.host.hid import Device as HidDevice, KEY_DOWN  # noqa: E402

FIELDS = {
    2: ("bLength", "bDescriptorType", ("wTotalLength", 2), "bNumInterfaces", "bConfigurationValue",
        "iConfiguration", "bmAttributes", "bMaxPower"),
    4: ("bLength", "bDescriptorType", "bInterfaceNumber", "bAlternateSetting", "bNumEndpoints",
        "bInterfaceClass", "bInterfaceSubClass", "bInterfaceProtocol", "iInterface"),
    5: ("bLength", "bDescriptorType", "bEndpointAddress", "bmAttributes", ("wMaxPacketSize", 2), "bInterval",
        "bRefresh", "bSynchAddress"),
}


class Desc:
    def __init__(self, raw):
        self.extra_descriptors = []
        pos = 0
        for field in FIELDS[raw[1]]:
            name, size = field if isinstance(field, tuple) else (field, 1)
            value = int.from_bytes(raw[pos:pos + size], "little") if pos < len(raw) else 0
            setattr(self, name, value)
            pos += size
        self.eps = []
        self.alts = []

    def interfaces(self):
        return self.alts

    def endpoints(self):
        return self.eps


def parse(raw):
    """A configuration as libusb holds it: a descriptor libusb doesn't know
    goes into the extra bytes of the one before it."""
    cfg = Desc(raw[:raw[0]])
    last = cfg
    i = raw[0]
    while i < len(raw):
        piece = raw[i:i + raw[i]]
        if piece[1] == 4:
            last = Desc(piece)
            cfg.alts.append(last)
        elif piece[1] == 5:
            ep = Desc(piece)
            cfg.alts[-1].eps.append(ep)
            last = ep
        else:
            last.extra_descriptors += list(piece)
        i += raw[i]
    return cfg


DFU_CONFIG = bytes([9, 2, 0, 0, 1, 1, 0, 0x80, 50]) + b"".join(
    bytes([9, 4, 0, alt, 0, 0xFE, 1, 2, 4 + alt]) for alt in range(2)
) + bytes([9, 0x21, 0x0B, 0xFF, 0, 0x00, 0x04, 0x1A, 0x01])
DFU_CONFIG = DFU_CONFIG[:2] + len(DFU_CONFIG).to_bytes(2, "little") + DFU_CONFIG[4:]

# A boot keyboard, with an interface association, a HID class descriptor and
# an interrupt pair, behind a CDC function whose class descriptors sit
# between its interface and its endpoint.
KBD_CONFIG = bytes([9, 2, 0, 0, 2, 1, 0, 0x80, 50,
                    8, 0x0B, 0, 1, 2, 2, 0, 0,
                    9, 4, 0, 0, 1, 2, 2, 0, 0,
                    5, 0x24, 0, 0x10, 1,
                    7, 5, 0x83, 3, 8, 0, 16,
                    9, 4, 1, 0, 2, 3, 1, 1, 0,
                    9, 0x21, 0x11, 1, 0, 1, 0x22, 63, 0,
                    7, 5, 0x81, 3, 8, 0, 10,
                    7, 5, 0x01, 3, 8, 0, 10])
KBD_CONFIG = KBD_CONFIG[:2] + len(KBD_CONFIG).to_bytes(2, "little") + KBD_CONFIG[4:]

FLASH = bytes((i * 7 + i // 251) & 0xFF for i in range(0x2000))


class FakePyUSB:
    """A PyUSB device: new arrays out, timeouts raise, kernel drivers block claims."""

    def __init__(self, raw, kernel=()):
        self._cfg = parse(raw)
        self.bNumConfigurations = 1
        self.idVendor, self.idProduct = 0x0483, 0xDF11
        self.kernel = set(kernel)
        self.claimed = set()
        self.log = []
        self.reports = []
        self.state = 2

    def __iter__(self):
        return iter([self._cfg])

    def get_active_configuration(self):
        return self._cfg

    def set_configuration(self, value=None):
        raise AssertionError("set_configuration on a configured device")

    def is_kernel_driver_active(self, itf):
        return itf in self.kernel

    def detach_kernel_driver(self, itf):
        self.kernel.discard(itf)
        self.log.append(("detach", itf))

    def attach_kernel_driver(self, itf):
        if itf in self.claimed:
            raise USBError("busy", None, 16)
        self.kernel.add(itf)
        self.log.append(("attach", itf))

    def claim(self, itf):
        if itf in self.kernel:
            raise USBError("Resource busy", None, 16)
        self.claimed.add(itf)

    def release(self, itf):
        self.claimed.discard(itf)

    def set_interface_altsetting(self, interface, alternate_setting):
        self.log.append(("altsetting", interface, alternate_setting))

    def ctrl_transfer(self, request_type, request, value=0, index=0, data=None, timeout=None):
        if request_type & 0x1F == 1 and request_type & 0x60 != 0x40:
            self.claim(index & 0xFF)
        self.log.append(("ctrl", request_type, request, value))
        if request_type & 0x80:
            assert isinstance(data, int), "this fake, like PyUSB, only reads by length"
            if request_type == 0x80 and request == 6:
                text = "Flash".encode("utf-16-le")
                out = bytes([2 + len(text), 3]) + text
            elif request_type == 0xA1 and request == 3:
                out = bytes([0, 0, 0, 0, self.state, 0])
            elif request_type == 0xA1 and request == 2:
                self.state = 9
                out = FLASH[(value - 2) * 1024:(value - 1) * 1024]
            else:
                out = b""
            return array.array("B", out[:data])
        if request_type == 0x21 and request in (4, 6):
            self.state = 2
        return 0 if data is None else len(data)

    def read(self, endpoint, size, timeout=None):
        assert isinstance(size, int), "this fake, like PyUSB, only reads by length"
        if self.reports:
            return array.array("B", self.reports.pop(0)[:size])
        raise USBTimeoutError("Operation timed out", None, 110)

    def write(self, endpoint, data, timeout=None):
        return len(data)


class DescriptorTests(unittest.TestCase):
    def test_the_configuration_descriptor_is_rebuilt_byte_for_byte(self):
        for raw in (DFU_CONFIG, KBD_CONFIG):
            self.assertEqual(_usb_pyusb.Device(FakePyUSB(raw)).configuration_descriptor(), raw)

    def test_matching_opens_nothing(self):
        dev = FakePyUSB(DFU_CONFIG)
        self.assertTrue(Dfu.match(dev))
        self.assertFalse(Dfu.match(FakePyUSB(KBD_CONFIG)))
        self.assertEqual(dev.log, [])

    def test_a_device_whose_descriptors_cant_be_read_is_no_match(self):
        # libusb on Windows can't read some devices' configurations at all.
        class Unreadable(FakePyUSB):
            def __iter__(self):
                raise USBError("Entity not found", None, 2)

        self.assertFalse(Dfu.match(Unreadable(DFU_CONFIG)))
        self.assertFalse(HidDevice.match()(Unreadable(KBD_CONFIG)))


class DfuOverPyUSBTests(unittest.TestCase):
    def test_a_read_fills_the_packages_own_buffers(self):
        dev = FakePyUSB(DFU_CONFIG)
        dfu = Dfu(dev)
        # No DfuSe layout in these names, so addresses count from 0.
        self.assertEqual(dfu.read(0, 3000), FLASH[:3000])
        self.assertEqual(dfu.alternates(), [(0, "Flash"), (1, "Flash")])

    def test_set_interface_goes_through_libusb(self):
        dev = FakePyUSB(DFU_CONFIG)
        Dfu(dev).select(1)
        self.assertIn(("altsetting", 0, 1), dev.log)
        self.assertNotIn(("ctrl", 0x01, 0x0B, 1), dev.log)


class HidOverPyUSBTests(unittest.TestCase):
    def test_kernel_driver_is_detached_and_given_back(self):
        dev = FakePyUSB(KBD_CONFIG, kernel=(1,))
        kbd = HidDevice(dev)
        self.assertEqual(dev.kernel, set())
        dev.reports.append(bytes([2, 0, 4, 0, 0, 0, 0, 0]))
        self.assertEqual(kbd.read(5)[0], KEY_DOWN)
        kbd.close()
        self.assertEqual(dev.kernel, {1})
        self.assertEqual(dev.claimed, set())

    def test_a_poll_that_finds_nothing_returns_none(self):
        kbd = HidDevice(FakePyUSB(KBD_CONFIG))
        self.assertIsNone(kbd.read(1))

    def test_drivers_come_back_after_every_interface_is_released(self):
        # cdc_acm takes both of a serial port's interfaces at once, and
        # can't while either is held.
        dev = FakePyUSB(KBD_CONFIG, kernel=(0, 1))
        host = _usb_pyusb.Device(dev)
        host._claim(0)
        host._claim(1)
        host._release_all()
        self.assertEqual(dev.kernel, {0, 1})
        attaches = [i for i, entry in enumerate(dev.log) if entry[0] == "attach"]
        self.assertEqual(len(attaches), 2)

    def test_a_negative_timeout_needs_raise_on_timeout_false(self):
        host = _usb_pyusb.Device(FakePyUSB(KBD_CONFIG))
        with self.assertRaises(ValueError):
            host.read(0x81, bytearray(8), -1)
        self.assertEqual(host.read(0x81, bytearray(8), -1, raise_on_timeout=False), 0)


if __name__ == "__main__":
    unittest.main()
