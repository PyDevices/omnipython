# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""usbdev.device.cpusb with a real endpointkit registry, on CPython and unix CircuitPython.

    python tests/usb_device_cpusb_checks.py SCRATCH   # from the repo root, SCRATCH an empty folder

``usb_hid``, ``supervisor`` and ``storage`` are stand-ins. A tick is made as
the picker makes it, and the boot.py block it wrote is run against the saved
store, so a check sees the roles the next start would turn on.
test_usb_device_cpusb.py runs this under both interpreters.
"""

import json
import os
import sys

_root = os.getcwd()
sys.path.insert(0, _root + "/packages/endpointkit")
sys.path.insert(0, _root + "/packages/usb/usbdev-device-endpoints")
sys.path.insert(0, _root + "/lib")

FAILS = []


def check(cond, what):
    if cond:
        print("ok   ", what)
    else:
        FAILS.append(what)
        print("FAIL ", what)


class Mount:
    readonly = False


class Storage:
    drive_off = False

    @classmethod
    def getmount(cls, path):
        return Mount

    @classmethod
    def disable_usb_drive(cls):
        cls.drive_off = True


class Device:
    def __init__(self, usage_page=0, usage=0, name=""):
        self.usage_page = usage_page
        self.usage = usage
        self.name = name


class UsbHid:
    """What CircuitPython started with: a keyboard. ``enable`` records the block's call."""

    class Device(Device):
        KEYBOARD = Device(1, 6, "KEYBOARD")
        CONSUMER_CONTROL = Device(12, 1, "CONSUMER_CONTROL")
        MOUSE = Device(1, 2, "MOUSE")

    devices = (Device.KEYBOARD,)
    enabled = "unset"

    @classmethod
    def enable(cls, devices):
        cls.enabled = [d.name for d in devices]

    @classmethod
    def disable(cls):
        cls.enabled = []


class Supervisor:
    class runtime:
        usb_connected = True


for name, fake in (("usb_hid", UsbHid), ("storage", Storage), ("supervisor", Supervisor)):
    sys.modules[name] = fake

import endpointkit  # noqa: E402
from usbdev.device import cpboot, cpusb  # noqa: E402

KEYS, MOUSE, DRIVE = "usb-device-keys-out:0", "usb-device-pointer-out:0", "usb-device-storage-out:drive"


def exists(path):
    try:
        os.stat(path)
    except OSError:
        return False
    return True


def read(path):
    with open(path) as f:
        return f.read()


def the_next_start():
    """What the block in boot.py turns on, run against the saved store."""
    if exists(cpboot._TRIED_FILE):
        os.remove(cpboot._TRIED_FILE)  # the program of the start before ran
    UsbHid.enabled = "unset"
    Storage.drive_off = False
    exec(compile(read(cpboot._BOOT), "boot.py", "exec"), {})
    return UsbHid.enabled, Storage.drive_off


def find(registry, endpoint_id):
    return registry.find(endpoint_id)


def main(scratch):
    cpboot.storage = Storage
    cpboot._BOOT, cpboot._STORE, cpboot._ERROR_FILE = scratch + "/boot.py", scratch + "/store.json", scratch + "/usb_roles.err"

    cpboot._TRIED_FILE = scratch + "/usb_roles.tried"
    open(cpboot._TRIED_FILE, "w").close()
    registry = endpointkit.Registry(store=cpboot._STORE)
    made = cpusb.register(registry)
    check(len(made) == 4, "a keyboard, mouse, gamepad and drive provider register")
    check(not exists(cpboot._BOOT), "registering writes nothing")
    check(not exists(cpboot._TRIED_FILE), "a program that gets to register clears the mark of a start that was trying roles")
    registry.poll()
    check(registry.chosen("keys.out") == [KEYS] and registry.chosen("pointer.out") == [], "the first poll ticks what the board started with")
    check(registry.chosen("storage.out") == [DRIVE], "the drive starts ticked, as CircuitPython shares it")
    check(not exists(cpboot._BOOT), "seeding the ticks writes no boot.py")
    check(not find(registry, KEYS).caps["reset"] and not find(registry, MOUSE).caps["reset"], "nothing waits for a reset yet")
    device = registry.find_device("usb:local")
    check(device is not None and device.name == "USB port", "the roles sit under the USB port")

    registry.select("pointer.out", [MOUSE])
    check(find(registry, MOUSE).state == endpointkit.AVAILABLE, "a ticked mouse the host can't see yet isn't connected")
    check(find(registry, MOUSE).caps["reset"] is True, "a ticked mouse that isn't running waits for a reset")
    check(find(registry, KEYS).caps["reset"] is False, "the running keyboard doesn't")
    check(the_next_start() == (["KEYBOARD", "CONSUMER_CONTROL", "MOUSE"], False), "the next start turns on keyboard and mouse and leaves the drive")
    registry.select("keys.out", [])
    check(find(registry, KEYS).caps["reset"] is True, "an unticked keyboard that is running waits for a reset")
    registry.select("storage.out", ["usb-device-storage-out:off"])
    check(the_next_start() == (["MOUSE"], True), "unticking the keyboard and the drive turns them off at the next start")
    registry.select("pointer.out", [])
    registry.select("keys.out", [KEYS])
    registry.select("storage.out", [DRIVE])
    check(the_next_start() == (["KEYBOARD", "CONSUMER_CONTROL"], False), "ticking back what was running gives the start it began with")
    check(not find(registry, KEYS).caps["reset"] and not find(registry, MOUSE).caps["reset"], "and nothing waits for a reset")

    state = json.loads(read(cpboot._STORE))
    check(state["devices"]["usb:local"]["roles_set"] is True, "the store says the page has set the roles")

    # A start after that: providers register, then the store comes back.
    again = endpointkit.Registry()
    cpusb.register(again)
    again.set_store(json.loads(read(cpboot._STORE)))
    again.poll()
    check(again.chosen("keys.out") == [KEYS] and again.chosen("pointer.out") == [], "a restored store is kept, not seeded over")
    check(find(again, MOUSE).caps["reset"] is False and find(again, KEYS).caps["reset"] is False, "a restored tick that matches what runs waits for nothing")
    check(find(again, KEYS).state == endpointkit.CONNECTED, "a ticked role with a host on the cable is connected")
    saved = json.loads(read(cpboot._STORE))
    saved["selection"]["pointer.out"] = [MOUSE]
    os.remove(cpboot._BOOT)
    again.set_store(saved)
    check(find(again, MOUSE).caps["reset"] is True and exists(cpboot._BOOT), "a tick restored from the store writes the block and waits for a reset")

    # A drive the computer has writable.
    Mount.readonly = True
    os.remove(cpboot._BOOT)
    locked = endpointkit.Registry()
    cpusb.register(locked)
    locked.poll()
    ep = find(locked, KEYS)
    check(ep.state == endpointkit.UNAVAILABLE and "storage.remount" in ep.caps["why"], "a read-only drive makes the roles unavailable and says how to fix it")
    check(locked.chosen("keys.out") == [], "and nothing is ticked on its behalf")
    Mount.readonly = False

    # A start whose block failed.
    with open(cpboot._ERROR_FILE, "w") as f:
        f.write("GAMEPAD")
    failed = endpointkit.Registry()
    providers = cpusb.register(failed)
    failed.poll()
    check("failed: GAMEPAD" in find(failed, KEYS).caps["why"], "a block that failed shows its reason")
    os.remove(cpboot._ERROR_FILE)
    check(len(providers) == 4, "the same providers register again")

    if FAILS:
        print("%d checks failed" % len(FAILS))
        sys.exit(1)
    print("all checks passed on", sys.implementation.name)


main(sys.argv[1])
