# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Keep the USB roles you tick on a CircuitPython board across resets.

CircuitPython fixes what its USB port offers before your program runs, in
``boot.py``, and changes nothing until the board resets. This module writes
the part of ``boot.py`` that reads your ticks (`usbdev.device.cpusb` shows
them) and turns on exactly those roles, so every start applies them::

    from usbdev.device import cpboot

    if cpboot.writable():
        cpboot.install()   # boot.py now applies the ticks at each start
    cpboot.remove()        # and this takes it out again

The lines sit between ``# BEGIN omnipython usb`` and ``# END omnipython usb``.
Anything else in ``boot.py`` stays as you wrote it. The block goes last, so
a ``usb_hid.enable()`` of your own earlier in the file is replaced by what's
ticked. It never touches ``usb_cdc``, so the board's serial console stays,
and safe mode skips ``boot.py`` altogether. If the block can't do its work,
it leaves USB as CircuitPython sets it and writes the reason to
``/usb_roles.err``; the next start that works removes that file. A set of roles
a chip can't carry fails after ``boot.py`` ends, in safe mode, where no program
runs. The block marks each attempt in ``/usb_roles.tried`` and the program
(`usbdev.device.cpusb`) clears the mark, so a start that finds it still there
turns every role off once and says why, so your program runs and you can untick one.

The block reads the ticks in ``/data/.connections.json``, where a board keeps
`endpointkit`'s choices, and does nothing until `usbdev.device.cpusb` has put
its settings there.

Only a program can write ``boot.py``, and CircuitPython lets it only while the
computer doesn't have the CIRCUITPY drive writable. Put
``import storage; storage.remount("/", False)`` in ``boot.py`` once and reset:
the computer then sees the drive read-only and the board can save.
"""

import os

try:
    import storage
except ImportError:
    storage = None

_BEGIN = "# BEGIN omnipython usb"
_END = "# END omnipython usb"
_BOOT = "/boot.py"
_STORE = "/data/.connections.json"
_ERROR_FILE = "/usb_roles.err"
_TRIED_FILE = "/usb_roles.tried"
_READ_ONLY = (
    "This board can't save USB settings: its drive is read-only to programs. "
    'Add `import storage; storage.remount("/", False)` to boot.py once, then reset.'
)

# Sixteen buttons, a hat that reads 0 when centred and X, Y, Z, Rz, report ID 4,
# seven bytes: what `usb_hid.Device.GAMEPAD` is on MicroPython with omnipython's
# usb_hid, for firmware that has no gamepad of its own.
_GAMEPAD = bytes((
    0x05, 0x01, 0x09, 0x05, 0xA1, 0x01, 0x85, 0x04,
    0x05, 0x09, 0x19, 0x01, 0x29, 0x10, 0x15, 0x00, 0x25, 0x01, 0x75, 0x01, 0x95, 0x10, 0x81, 0x02,
    0x05, 0x01, 0x09, 0x39, 0x15, 0x01, 0x25, 0x08, 0x35, 0x00, 0x46, 0x3B, 0x01, 0x65, 0x14,
    0x75, 0x04, 0x95, 0x01, 0x81, 0x42, 0x35, 0x00, 0x45, 0x00, 0x65, 0x00, 0x81, 0x03,
    0x09, 0x30, 0x09, 0x31, 0x09, 0x32, 0x09, 0x35, 0x15, 0x81, 0x25, 0x7F, 0x75, 0x08, 0x95, 0x04, 0x81, 0x02,
    0xC0,
))

_BLOCK = '''%(begin)s
# Turns on the USB roles ticked on the board's Devices page. Written by
# usbdev.device.cpboot: change the roles on that page, not here.
try:
    import json
    import os
    import storage
    import usb_hid

    def has(ticked, kind):
        return "usb-device-" + kind.replace(".", "-") + ":0" in ticked.get(kind, ())

    try:
        with open("%(store)s") as f:
            kept = json.load(f)
    except OSError:
        kept = {}
    if kept.get("devices", {}).get("usb:local", {}).get("roles_set"):
        ticked = kept.get("selection", {})
        try:
            os.remove("%(tried)s")
        except OSError:
            pass
        else:
            usb_hid.disable()
            storage.disable_usb_drive()
            raise RuntimeError("The last start with these USB roles never got to your program, "
                               "which CircuitPython does when a chip can't carry them all. "
                               "Every role is off for this start: untick one and reset.")
        try:
            open("%(tried)s", "w").close()
        except OSError:
            pass
        devices = []
        if has(ticked, "keys.out"):
            devices.extend((usb_hid.Device.KEYBOARD, usb_hid.Device.CONSUMER_CONTROL))
        if has(ticked, "pointer.out"):
            devices.append(usb_hid.Device.MOUSE)
        if has(ticked, "gamepad.out"):
            devices.append(getattr(usb_hid.Device, "GAMEPAD", None) or usb_hid.Device(
                report_descriptor=bytes.fromhex("%(gamepad)s"),
                usage_page=1, usage=5, report_ids=(4,), in_report_lengths=(7,), out_report_lengths=(0,)))
        if devices:
            usb_hid.enable(tuple(devices))
        else:
            usb_hid.disable()
        if "usb-device-storage-out:drive" not in ticked.get("storage.out", ()):
            storage.disable_usb_drive()
    try:
        os.remove("%(error)s")
    except OSError:
        pass
except Exception as e:
    try:
        with open("%(error)s", "w") as f:
            f.write(str(e) or e.__class__.__name__)
    except OSError:
        pass
%(end)s
'''


def block():
    """The lines `install` puts in ``boot.py``, markers included.

    Returns:
        str: the block, ending in a newline.
    """
    return _BLOCK % {"begin": _BEGIN, "end": _END, "store": _STORE, "error": _ERROR_FILE,
                    "tried": _TRIED_FILE,
                    "gamepad": _GAMEPAD.hex()}


def writable():
    """Whether a program can write ``boot.py`` now.

    Returns:
        bool: True when the board's drive isn't read-only to programs.
    """
    if storage is None:
        return False
    return not storage.getmount("/").readonly


def install():
    """Put the block in ``boot.py``, making the file if there isn't one.

    A block already there is replaced, so a changed block takes effect and a
    current one leaves the file alone.

    Returns:
        bool: True when ``boot.py`` changed.

    Raises:
        OSError: the drive is read-only to programs; the message says how to
            let the board write it.
        ValueError: ``boot.py`` has the begin line and no end line.
    """
    if not writable():
        raise OSError(_READ_ONLY)
    text = _read()
    new = _with_block(text, block())
    if new == text:
        return False
    _write(new)
    return True


def remove():
    """Take the block out of ``boot.py``, leaving every other line as it was.

    The file goes too when nothing else was in it.

    Returns:
        bool: True when there was a block to take out.

    Raises:
        OSError: the drive is read-only to programs.
        ValueError: ``boot.py`` has the begin line and no end line.
    """
    text = _read()
    new = _with_block(text, "")
    if new == text:
        return False
    if not writable():
        raise OSError(_READ_ONLY)
    if new.strip():
        _write(new)
    else:
        os.remove(_BOOT)
    return True


def _read():
    try:
        with open(_BOOT) as f:
            return f.read()
    except OSError:
        return ""


def _write(text):
    with open(_BOOT, "w") as f:
        f.write(text)
    if hasattr(os, "sync"):
        os.sync()


def _with_block(text, new):
    """*text* with its block replaced by *new*, or *new* added at the end."""
    lines = text.splitlines(True)
    first = _marker(lines, _BEGIN, 0)
    if first is None:
        if not new:
            return text
        if text and not text.endswith("\n"):
            text += "\n"
        return text + ("\n" if text else "") + new
    last = _marker(lines, _END, first)
    if last is None:
        raise ValueError("boot.py has %r and no %r after it" % (_BEGIN, _END))
    if not new and first and not lines[first - 1].strip():
        first -= 1  # the blank line install put before the block
    return "".join(lines[:first]) + new + "".join(lines[last + 1:])


def _marker(lines, marker, start):
    for i in range(start, len(lines)):
        if lines[i].rstrip() == marker:
            return i
    return None
