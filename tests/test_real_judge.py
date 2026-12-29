"""The judge of the real test (tests/real/judge.py) has to measure right: checked with pictures that are drawn here."""
import tests  # first: a temporary settings folder, and hands off the mouse

import unittest
from types import SimpleNamespace as N

import numpy as np

from tests.real import judge


class TestReach(unittest.TestCase):
    """Where a translation begins and ends, also if it is wider than the cover on the original."""

    def setUp(self):
        self.picture = np.zeros((60, 600, 4), np.uint8)
        self.row = 20, 40

    def label(self, cover, letters, behind, color):
        top, bottom = self.row
        self.picture[top - 4:bottom + 4, cover[0]:cover[1]] = (*[behind] * 3, 255)
        for x in range(letters[0], letters[1] - 3, 8):  # upright strokes, 2 pixels wide
            self.picture[top:bottom, x:x + 2] = (*[color] * 3, 255)

    def found(self, own, other):
        rect = own[0], self.row[0], own[1], self.row[1]
        region = judge._reach(N(rect=rect), self.picture, [rect, (other[0], self.row[0], other[1], self.row[1])])
        columns = np.flatnonzero(judge._strokes(self.picture[region[1]:region[3], region[0]:region[2]]).any(axis=0))
        return region[0] + columns[0], region[0] + columns[-1] + 1

    def test_letters_beside_the_cover_belong_to_it(self):
        self.label((100, 160), (72, 192), 150, 0)
        self.label((400, 460), (372, 492), 150, 0)
        self.assertEqual(self.found((100, 160), (400, 460)), (72, 186))
        self.assertEqual(self.found((400, 460), (100, 160)), (372, 486))

    def test_white_letters_next_to_black_ones_on_a_light_cover(self):
        self.label((100, 160), (72, 192), 60, 255)
        self.label((280, 460), (240, 492), 205, 0)
        self.assertEqual(self.found((100, 160), (280, 460)), (72, 186))
        self.assertEqual(self.found((280, 460), (100, 160)), (240, 490))

    def test_a_translation_in_a_wrong_place_is_still_reported(self):
        self.label((100, 160), (92, 212), 150, 0)
        told = []
        rect = 100, 20, 160, 40
        region = judge._reach(N(rect=rect), self.picture, [rect])
        judge._place(N(text="設定", ink=rect), self.picture[region[1]:region[3], region[0]:region[2]], region, told.append)
        self.assertEqual(len(told), 1)


if __name__ == "__main__":
    unittest.main()
