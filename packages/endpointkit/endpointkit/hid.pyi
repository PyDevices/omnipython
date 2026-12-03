# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Which of ``keys``, ``pointer`` and ``gamepad`` a HID device serves."""

from collections.abc import Sequence

KINDS: tuple[str, str, str]

def report_kinds(report: bytes | bytearray | memoryview | Sequence[int]) -> list[str]:
    """The kinds a HID report descriptor's application collections name."""

def class_kinds(cod: int) -> list[str]:
    """The kinds a Bluetooth Classic device's Class of Device names."""

def appearance_kinds(appearance: int) -> list[str]:
    """The kinds a Bluetooth LE appearance names."""
