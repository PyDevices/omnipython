# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Freeze boarddev into your firmware."""

metadata(
    description="Board settings, identity and peripheral discovery.",
    version="0.0.0",
)

# Audio helpers use audiodev when you call them.

module("boarddev.py", base_path="../../lib")
