# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Freeze omip into your firmware."""

metadata(
    description="Install, update and remove packages on your device.",
    version="0.0.0",
)

# An online board can install packages with this file alone.

module("omip.py", base_path="../../lib")
