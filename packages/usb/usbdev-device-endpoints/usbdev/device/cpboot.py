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
``/usb_roles.err``; the next start that works removes that file.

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
_READ_ONLY = (
    "This board can't save USB settings: its drive is read-only to programs. "
    'Add `import storage; storage.remount("/", False)` to boot.py once, then reset.'
)

_BLOCK = '''%(begin)s
# Turns on the USB roles ticked on the board's Devices page. Written by
# usbdev.device.cpboot: change the roles on that page, not here.
try:
    import json
    import os
    import storage
    import usb_hid

    try:
        with open("%(store)s") as f:
            kept = json.load(f)
    except OSError:
        kept = {}
    if kept.get("devices", {}).get("usb:local", {}).get("roles_set"):
        ticked = kept.get("selection", {})
        devices = []
        for kind, names in (("keys.out", ("KEYBOARD", "CONSUMER_CONTROL")),
                            ("pointer.out", ("MOUSE",)), ("gamepad.out", ("GAMEPAD",))):
            if "usb-device-" + kind.replace(".", "-") + ":0" in ticked.get(kind, ()):
                devices.extend(getattr(usb_hid.Device, name) for name in names)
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
    return _BLOCK % {"begin": _BEGIN, "end": _END, "store": _STORE, "error": _ERROR_FILE}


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
