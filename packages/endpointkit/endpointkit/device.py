# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Name the endpoints of a board that is the device: a keyboard, a drive or a network adapter to a computer.

When the board plugs into a computer as a USB device, or pairs with one as a
Bluetooth keyboard, the endpoint is the other end, the computer, and the kind
says what flows, seen from the board:

- What the board's programs read or play keeps the kind a device on the
  board's own host port has. MIDI from the computer is ``midi.in``, the
  board's sound sent to it is ``audio.out``, so an app that reads
  ``midi.in`` hears the computer with no change.
- What the board offers itself as gets the kind with ``.out``, since the
  plain kind is what the board reads (``keys`` lists keyboards plugged into
  the board): ``keys.out`` is where the board's key presses go.

A provider's name is ``<transport>-device-<kind>``, with the kind's dots as
dashes, so it never meets a host-side name like ``usb-keys``::

    from endpointkit import device

    device.add("keys.out")                  # the kind, with its title and icon
    device.provider_name("usb", "keys.out") # "usb-device-keys-out"
    device.provider_name("usb", "midi.in")  # "usb-device-midi-in"

Its endpoints carry ``{"role": "device"}`` in their caps, and are labelled
for the other end: "Computer over USB".
"""

import endpointkit

#: The kinds a board offers itself as: how many of each can be chosen, what a
#: person calls them, and their icon. The titles read like "Cast to".
KINDS = {
    "keys.out": (endpointkit.MANY, "Keyboard to", "keyboard"),
    "pointer.out": (endpointkit.MANY, "Mouse to", "mouse"),
    "gamepad.out": (endpointkit.MANY, "Gamepad to", "sports_esports"),
    "storage.out": (endpointkit.ONE, "Share over USB", "save"),
    "net.out": (endpointkit.MANY, "Network to", "lan"),
    "camera.out": (endpointkit.ONE, "Webcam to", "videocam"),
    "soundcard.out": (endpointkit.ONE, "Sound card to", "headset_mic"),
}

#: The ``role`` cap every device-side endpoint carries.
ROLE = "device"

#: What a USB device-side endpoint is called: the computer the board is plugged into.
USB_LABEL = "Computer over USB"


def add(kind):
    """Make the device-side *kind* known to endpointkit, with its title and icon.

    Raises:
        KeyError: *kind* isn't one of `KINDS`.
    """
    count, title, icon = KINDS[kind]
    endpointkit.add_kind(kind, count, title, icon)


def provider_name(transport, kind):
    """The provider name for *transport* (``"usb"``, ``"bt"``, ``"ble"``) serving *kind* as the device."""
    return "%s-device-%s" % (transport, kind.replace(".", "-"))
