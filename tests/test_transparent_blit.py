# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""The transparent-blit helpers send exactly the runs that aren't the key."""

import unittest

import displaydev


class TestTransparentBlit(unittest.TestCase):
    def test_rgb565_sends_the_runs_that_are_not_the_key(self):
        key = 0xF81F
        px = [key, 1, 2, key, key, 3, key]
        buf = b"".join(p.to_bytes(2, "little") for p in px)
        runs = []
        displaydev._blit_transparent_rgb565(
            lambda b, x, y, w, h: runs.append((bytes(b), x, y, w, h)), buf, 10, 20, 7, 1, key
        )
        self.assertEqual(
            runs,
            [(buf[2:6], 11, 20, 2, 1), (buf[10:12], 15, 20, 1, 1)],
        )

    def test_generic_sends_the_runs_that_are_not_the_key(self):
        key = 0xFF00FF
        k = key.to_bytes(3, "little")
        buf = k + b"\x01\x02\x03" + k + b"\x04\x05\x06\x07\x08\x09"
        runs = []
        displaydev._blit_transparent_generic(
            lambda b, x, y, w, h: runs.append((bytes(b), x, y, w, h)), buf, 0, 5, 5, 1, 3, key
        )
        self.assertEqual(runs, [(buf[3:6], 1, 5, 1, 1), (buf[9:], 3, 5, 2, 1)])
