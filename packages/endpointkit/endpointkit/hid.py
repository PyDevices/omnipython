# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Which of ``keys``, ``pointer`` and ``gamepad`` a HID device serves.

Every transport that finds keyboards, mice and gamepads sorts them the same
way: USB host and Bluetooth Classic by the device's report descriptor once it
can be read, Bluetooth Classic by its Class of Device before that, and
Bluetooth LE by the appearance it advertises::

    from endpointkit import hid

    hid.report_kinds(descriptor)     # ["keys", "pointer"] for a keyboard with a touchpad
    hid.class_kinds(0x002540)        # ["keys"]: a Bluetooth keyboard
    hid.appearance_kinds(0x03C4)     # ["gamepad"]
"""

#: The kinds a HID device can serve, in the order a provider registers them.
KINDS = ("keys", "pointer", "gamepad")

# HID Generic Desktop usages that name what a device is.
_USAGE_KINDS = {1: "pointer", 2: "pointer", 4: "gamepad", 5: "gamepad", 6: "keys", 7: "keys", 8: "gamepad"}


def report_kinds(report):
    """The kinds a HID report descriptor's application collections name.

    A combined receiver can name several: ``["keys", "pointer"]``. Usages
    other than Generic Desktop's keyboard, mouse, pointer, joystick and
    gamepad (media keys, a vendor's own) name none.
    """
    kinds = []
    page = 0
    usage = None
    i = 0
    n = len(report)
    while i < n:
        prefix = report[i]
        if prefix == 0xFE:  # a long item: its data length is the next byte
            i += 3 + (report[i + 1] if i + 1 < n else 0)
            continue
        size = (0, 1, 2, 4)[prefix & 3]
        value = 0
        for k in range(size):
            if i + 1 + k < n:
                value |= report[i + 1 + k] << (8 * k)
        tag = prefix & 0xFC
        if tag == 0x04:      # Usage Page
            page = value
        elif tag == 0x08:    # Usage
            if usage is None:
                usage = (value >> 16, value & 0xFFFF) if size == 4 else (page, value)
        elif tag == 0xA0:    # Collection
            if value == 1 and usage is not None and usage[0] == 1:
                kind = _USAGE_KINDS.get(usage[1])
                if kind and kind not in kinds:
                    kinds.append(kind)
            usage = None
        elif tag == 0x80 or tag == 0x90 or tag == 0xB0:  # Input, Output, Feature
            usage = None
        i += 1 + size
    return kinds


# The Bluetooth Class of Device's major class for keyboards, mice and game
# controllers (bits 8 to 12), and its minor class's two halves (bits 6 and 7:
# keyboard, pointing device or both; bits 2 to 5: joystick, gamepad, tablet).
_PERIPHERAL = 5


def class_kinds(cod):
    """The kinds a Bluetooth Classic device's Class of Device names.

    A peripheral that doesn't say which kind it is gets all three, since
    only its report descriptor can tell; anything that isn't a peripheral
    (a phone, headphones) gets none.
    """
    if (cod >> 8) & 0x1F != _PERIPHERAL:
        return []
    upper = (cod >> 6) & 3
    lower = (cod >> 2) & 0xF
    kinds = []
    if upper in (1, 3):
        kinds.append("keys")
    if upper in (2, 3) or lower == 5:   # a pointing device, or a digitizer tablet
        kinds.append("pointer")
    if lower in (1, 2):                 # a joystick or a gamepad
        kinds.append("gamepad")
    return kinds or list(KINDS)


# Bluetooth LE appearances in the HID category (0x03C0 to 0x03CF), by subcategory.
_APPEARANCE_KINDS = {
    1: ("keys",), 2: ("pointer",), 3: ("gamepad",), 4: ("gamepad",),
    5: ("pointer",), 7: ("pointer",), 9: ("pointer",),
}


def appearance_kinds(appearance):
    """The kinds a Bluetooth LE appearance names: a keyboard, a mouse, a
    joystick or gamepad, a tablet or touchpad. The plain HID appearance, or
    none at all, gets all three, since only the Report Map can tell; any
    other category gets none."""
    if not appearance:
        return list(KINDS)
    if appearance >> 6 != 0x0F:
        return []
    return list(_APPEARANCE_KINDS.get(appearance & 0x3F, KINDS))
