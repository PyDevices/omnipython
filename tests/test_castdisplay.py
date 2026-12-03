# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Run castdisplay's own tests (packages/castdisplay/tests) under unittest.

They cover pycast's MPEG-TS muxer against castif's and uibcinput's HID
decoding, all on CPython without a network or ffmpeg.
"""

import os
import unittest

import _env  # noqa: F401  lib/ first, ahead of an installed copy

HERE = os.path.dirname(os.path.abspath(__file__))
TESTS = os.path.join(os.path.dirname(HERE), "packages", "castdisplay", "tests")


def load_tests(loader, standard_tests, pattern):
    # A loader of its own: discover() keeps the top-level folder it is given,
    # and the shared one would then refuse every test module after this one.
    standard_tests.addTests(unittest.TestLoader().discover(TESTS, top_level_dir=TESTS))
    return standard_tests


if __name__ == "__main__":
    unittest.main()
