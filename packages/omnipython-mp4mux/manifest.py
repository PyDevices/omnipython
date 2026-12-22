# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Freeze omnipython-mp4mux into your firmware."""

metadata(
    description="Write fragmented MP4 streams.",
    version="0.0.0",
)

module("avmp4mux.py", base_path="../../lib")
