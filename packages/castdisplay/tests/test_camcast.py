# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""camcast's picture geometry: the crop that fills the TV and the scaler's turns."""
import os
import sys
import unittest

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, ".."))

from castdisplay import camcast  # noqa: E402


class Crop(unittest.TestCase):
    def test_four_by_three_to_sixteen_by_nine(self):
        # The OV5647's binned 1280x960 loses bands top and bottom.
        self.assertEqual(camcast.crop(1280, 960, 1280, 720), (0, 120, 1280, 720))

    def test_wider_camera_loses_the_sides(self):
        self.assertEqual(camcast.crop(1920, 720, 1280, 720), (320, 0, 1280, 720))

    def test_same_shape_keeps_everything(self):
        self.assertEqual(camcast.crop(1920, 1080, 1280, 720), (0, 0, 1920, 1080))

    def test_edges_are_even(self):
        for cw, ch in ((1281, 961), (800, 601), (1000, 999)):
            for w, h in camcast.SIZES:
                x, y, cw2, ch2 = camcast.crop(cw, ch, w, h)
                self.assertEqual((x % 2, y % 2, cw2 % 2, ch2 % 2), (0, 0, 0, 0))
                self.assertLessEqual(x + cw2, cw)
                self.assertLessEqual(y + ch2, ch)

    def test_sizes_suit_the_encoder(self):
        for w, h in camcast.SIZES:
            self.assertEqual((w % 16, h % 16), (0, 0))


class Turn(unittest.TestCase):
    def test_turns(self):
        self.assertEqual(camcast.turn(False, False), (0, False))
        self.assertEqual(camcast.turn(False, True), (0, True))
        self.assertEqual(camcast.turn(True, False), (180, True))
        self.assertEqual(camcast.turn(True, True), (180, False))


if __name__ == "__main__":
    unittest.main()
