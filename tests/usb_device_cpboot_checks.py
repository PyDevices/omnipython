# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""usbdev.device.cpboot's boot.py block, runnable on CPython and unix CircuitPython.

    python tests/usb_device_cpboot_checks.py SCRATCH   # from the repo root, SCRATCH an empty folder

The checks write boot.py under a scratch folder and run the block it makes
against stand-ins for ``usb_hid`` and ``storage`` that record what they were
asked, so they see which USB roles a start of the board would turn on.
test_usb_device_cpboot.py runs this under both interpreters.
"""

import json
import os
import sys

_root = os.getcwd()
sys.path.insert(0, _root + "/packages/endpointkit")
sys.path.insert(0, _root + "/packages/usb/usbdev-device-endpoints")
sys.path.insert(0, _root + "/lib")

from usbdev.device import cpboot  # noqa: E402

FAILS = []


def check(cond, what):
    if cond:
        print("ok   ", what)
    else:
        FAILS.append(what)
        print("FAIL ", what)


class Mount:
    readonly = False


class FakeStorage:
    """``storage``: records ``disable_usb_drive()``."""

    mount = Mount()
    drive_off = False

    @classmethod
    def getmount(cls, path):
        return cls.mount

    @classmethod
    def disable_usb_drive(cls):
        cls.drive_off = True

    @classmethod
    def remount(cls, path, readonly):
        pass


class Device:
    def __init__(self, name=None, **kwargs):
        self.name = name or "custom, usage %d" % kwargs["usage"]


class FakeUsbHid:
    """``usb_hid``: records what ``enable()`` and ``disable()`` were given."""

    class Device(Device):
        KEYBOARD = Device("KEYBOARD")
        CONSUMER_CONTROL = Device("CONSUMER_CONTROL")
        MOUSE = Device("MOUSE")

    enabled = "unset"
    refuse = None

    @classmethod
    def enable(cls, devices):
        if cls.refuse:
            raise ValueError(cls.refuse)
        cls.enabled = [d.name for d in devices]

    @classmethod
    def disable(cls):
        cls.enabled = []


def exists(path):
    try:
        os.stat(path)
    except OSError:
        return False
    return True


def read(path):
    with open(path) as f:
        return f.read()


def write(path, text):
    with open(path, "w") as f:
        f.write(text)


class Reset(BaseException):
    """What ``microcontroller.reset()`` does: nothing after it runs."""


class FakeMicrocontroller:
    @staticmethod
    def reset():
        raise Reset


class FakeSupervisor:
    class SafeModeReason:
        USB_TOO_MANY_ENDPOINTS = "endpoints"
        BROWNOUT = "brownout"

    class runtime:
        safe_mode_reason = None


def run_safemode(reason):
    """Run safemode.py's block in safe mode for *reason*; True when it reset the board."""
    FakeSupervisor.runtime.safe_mode_reason = reason
    sys.modules["microcontroller"] = FakeMicrocontroller
    sys.modules["supervisor"] = FakeSupervisor
    sys.modules["storage"] = FakeStorage
    try:
        exec(compile(cpboot._safe_block(), "safemode.py", "exec"), {})
    except Reset:
        return True
    return False


def run_block(store, kept=None):
    """Run the block as a start of the board would; what the fakes saw."""
    if kept is not None:
        write(store, kept if isinstance(kept, str) else json.dumps(kept))
    FakeUsbHid.enabled = "unset"
    FakeUsbHid.refuse = None
    FakeStorage.drive_off = False
    sys.modules["usb_hid"] = FakeUsbHid
    sys.modules["storage"] = FakeStorage
    exec(compile(cpboot.block(), "boot.py", "exec"), {})
    return FakeUsbHid.enabled, FakeStorage.drive_off


def ticked(*ids):
    kinds = {}
    for i in ids:
        kind = {"keys": "keys.out", "pointer": "pointer.out", "gamepad": "gamepad.out", "storage": "storage.out"}[i.split("-")[2]]
        kinds.setdefault(kind, []).append(i)
    return {"devices": {"usb:local": {"roles_set": True}}, "selection": kinds}


def main(scratch):
    cpboot.storage = FakeStorage
    boot = scratch + "/boot.py"
    store = scratch + "/store.json"
    err = scratch + "/usb_roles.err"
    safemode = scratch + "/safemode.py"
    cpboot._BOOT, cpboot._STORE, cpboot._ERROR_FILE, cpboot._SAFEMODE = boot, store, err, safemode
    cpboot._TRIED_FILE = scratch + "/usb_roles.tried"
    text = cpboot.block()
    check(text.startswith("# BEGIN omnipython usb\n") and text.endswith("# END omnipython usb\n"), "the block is between its markers")
    check(store in text and err in text, "the block names the store and the error file")

    check(cpboot.writable(), "a drive the program can write is writable")
    check(cpboot.install() is True and read(boot) == text, "install makes boot.py with the block")
    check(read(safemode) == cpboot._safe_block(), "and safemode.py with its own")
    check(cpboot.install() is False and read(boot) == text, "installing again changes nothing")
    check(cpboot.remove() is True and not exists(boot) and not exists(safemode), "remove deletes files that held only the blocks")
    check(cpboot.remove() is False, "remove with no boot.py has nothing to take out")

    mine = "import storage\nstorage.remount('/', False)\nprint('hi')\n"
    write(boot, mine)
    cpboot.install()
    check(read(boot).startswith(mine) and read(boot).endswith(text), "install goes after the lines already there")
    cpboot.remove()
    check(read(boot) == mine, "remove gives back the file as it was")
    write(boot, mine.rstrip("\n"))
    cpboot.install()
    cpboot.remove()
    check(read(boot) == mine.rstrip("\n") + "\n", "a file with no final newline comes back with one")

    old = "# BEGIN omnipython usb\nold = 1\n# END omnipython usb\nprint('after')\n"
    write(boot, "print('before')\n" + old)
    check(cpboot.install() is True, "an older block is replaced")
    check(read(boot) == "print('before')\n" + text + "print('after')\n", "only the lines between the markers change")

    write(boot, "print('x')\n# BEGIN omnipython usb\nold = 1\n")
    for call in (cpboot.install, cpboot.remove):
        try:
            call()
        except ValueError as exc:
            check("no '# END omnipython usb'" in str(exc), "%s refuses a block with no end" % call.__name__)
        else:
            check(False, "%s refuses a block with no end" % call.__name__)
    check(read(boot) == "print('x')\n# BEGIN omnipython usb\nold = 1\n", "a damaged block is left alone")

    os.remove(boot)
    FakeStorage.mount.readonly = True
    check(not cpboot.writable(), "a drive read-only to programs isn't writable")
    try:
        cpboot.install()
    except OSError as exc:
        check("storage.remount" in str(exc), "install says how to let the board write")
    else:
        check(False, "install says how to let the board write")
    check(not exists(boot), "a refused install writes nothing")
    write(boot, mine + text)
    try:
        cpboot.remove()
    except OSError:
        check(read(boot) == mine + text, "a refused remove leaves boot.py alone")
    else:
        check(False, "a refused remove leaves boot.py alone")
    FakeStorage.mount.readonly = False
    os.remove(boot)

    cpboot.storage = None
    check(not cpboot.writable(), "a port with no storage module isn't writable")
    for call in (cpboot.install, cpboot.remove):
        try:
            call()
        except OSError as exc:
            check("CircuitPython-only" in str(exc), "%s says it is CircuitPython-only there" % call.__name__)
        else:
            check(False, "%s says it is CircuitPython-only there" % call.__name__)
    cpboot.storage = FakeStorage

    # What a start does with the ticks in the store.
    check(run_block(store) == ("unset", False), "no store: nothing is touched")
    check(run_block(store, {"selection": {"keys.out": ["usb-device-keys-out:0"]}}) == ("unset", False),
          "ticks the page hasn't claimed are left alone")
    got = run_block(store, ticked("usb-device-keys-out:0", "usb-device-storage-out:drive"))
    check(got == (["KEYBOARD", "CONSUMER_CONTROL"], False), "a ticked keyboard enables keyboard and media keys, the drive stays")
    got = run_block(store, ticked("usb-device-keys-out:0", "usb-device-pointer-out:0"))
    check(got == (["KEYBOARD", "CONSUMER_CONTROL", "MOUSE"], True), "keyboard and mouse, and an unticked drive goes")
    check(run_block(store, ticked("usb-device-storage-out:drive")) == ([], False), "nothing ticked but the drive turns HID off")
    check(run_block(store, {"devices": {"usb:local": {"roles_set": True}}}) == ([], True), "everything unticked turns it all off")
    check(not exists(err), "a start that works leaves no error file")

    got = run_block(store, ticked("usb-device-gamepad-out:0"))
    check(got == (["custom, usage 5"], True), "a firmware with no gamepad gets one built from the descriptor")
    FakeUsbHid.Device.GAMEPAD = Device("GAMEPAD")
    check(run_block(store, ticked("usb-device-gamepad-out:0"))[0] == ["GAMEPAD"], "a firmware's own gamepad is used when it has one")
    del FakeUsbHid.Device.GAMEPAD
    FakeUsbHid.refuse = "Too many USB endpoints"
    sys.modules["usb_hid"], sys.modules["storage"] = FakeUsbHid, FakeStorage
    exec(compile(cpboot.block(), "boot.py", "exec"), {})
    check(read(err) == "Too many USB endpoints", "a role set the chip can't carry is left alone and the reason written")
    write(err, "old failure")
    run_block(store, ticked("usb-device-keys-out:0"))
    check(not exists(err), "the next start that works removes the error file")
    got = run_block(store, "{not json")
    check(got == ("unset", False) and exists(err), "a store that isn't JSON leaves USB alone and says why")

    ticks = ticked("usb-device-keys-out:0", "usb-device-pointer-out:0")
    on = (["KEYBOARD", "CONSUMER_CONTROL", "MOUSE"], True)
    run_block(store, ticks)
    check([run_block(store) for _ in range(3)] == [on] * 3 and not exists(cpboot._TRIED_FILE),
          "starts whose program calls nothing keep the roles on")
    check(not run_safemode("brownout") and not exists(cpboot._TRIED_FILE), "safe mode for another reason is left alone")
    check(run_safemode("endpoints") and read(cpboot._TRIED_FILE) == "overflow", "safe mode for too many endpoints leaves a note and resets")
    got = run_block(store)
    check(got == ([], False) and "more endpoints" in read(err), "the start after it turns HID off, keeps the drive and says why")
    check(not run_safemode("endpoints"), "an overflow with the roles already off stays in safe mode, so no reset loop")
    check(run_block(store) == on and not exists(cpboot._TRIED_FILE) and not exists(err), "and the start after that tries the ticks again")

    # An overflow that isn't the ticks': boot.py's block never gets to the note.
    for what, kept in (("a board that never ticked anything", {"selection": {}}), ("a store that isn't JSON", "{not json")):
        resets = []
        for _ in range(4):
            resets.append(run_safemode("endpoints"))
            run_block(store, kept)
        check(resets == [True, False, False, False], "with %s, an overflow resets once and then stays in safe mode" % what)
        cpboot.install()
        check(not exists(cpboot._TRIED_FILE), "and install clears the note, so a new tick gets a fresh try")

    if FAILS:
        print("%d checks failed" % len(FAILS))
        sys.exit(1)
    print("all checks passed on", sys.implementation.name)


main(sys.argv[1])
