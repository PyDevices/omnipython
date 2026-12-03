# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Name the endpoints of a board that is the device: a keyboard, a drive or a network adapter to a computer."""

KINDS: dict[str, tuple[int, str, str]]
ROLE: str
USB_LABEL: str

def add(kind: str) -> None:
    """Make the device-side *kind* known to endpointkit, with its title and icon."""

def provider_name(transport: str, kind: str) -> str:
    """The provider name for *transport* serving *kind* as the device."""
