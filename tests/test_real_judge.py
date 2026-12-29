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

    def test_two_colors_behind_the_letters(self):
        self.label((60, 200), (100, 160), 200, 0)
        self.picture[16:44, 60:85, :3] = 40  # the left end of the cover is dark, like the picture behind it
        self.picture[10:50, 196:200] = (20, 20, 20, 255)  # and its other edge
        told, rect = [], (100, 20, 160, 40)
        region = judge._reach(N(rect=rect), self.picture, [rect])
        judge._place(N(text="設定", ink=rect, rect=rect), self.picture[region[1]:region[3], region[0]:region[2]], region, told.append)
        self.assertEqual(told, [])

    def test_one_translation_for_two_lines(self):
        above, below = N(rect=(100, 5, 200, 25)), N(rect=(100, 32, 160, 52))
        self.picture[3:55, 95:205] = (150, 150, 150, 255)
        for x in range(100, 180, 8):
            self.picture[20:38, x:x + 2, :3] = 0
        self.assertTrue(judge._is_one_for_both(above, self.picture, [above, below]))
        self.assertTrue(judge._is_one_for_both(below, self.picture, [above, below]))

    def test_two_labels_of_a_list_are_two(self):
        above, below = N(rect=(100, 5, 200, 25)), N(rect=(100, 32, 160, 52))
        self.picture[3:55, 95:205] = (150, 150, 150, 255)
        for x in range(100, 180, 8):
            self.picture[8:22, x:x + 2, :3] = 0
            self.picture[35:49, x:x + 2, :3] = 0
        self.assertFalse(judge._is_one_for_both(above, self.picture, [above, below]))
        self.picture[35:49, :, :3] = 150  # and one that is only on the first line isn't in the middle
        self.assertFalse(judge._is_one_for_both(above, self.picture, [above, below]))

    def test_the_second_line_of_a_new_translation(self):
        boxes = [np.array([50, 5, 80, 10, 700]), np.array([50, 17, 60, 10, 500])]  # half of the pixels, as in _strays
        above, below = (100, 10, 260, 30), (100, 34, 220, 54)
        nothing = np.zeros_like(self.picture)
        for r in (above, below):
            self.picture[r[1]:r[3], r[0]:r[2]] = 255
        old = nothing.copy()
        old[below[1]:below[3], below[0]:below[2]] = 255
        self.assertTrue(judge._is_second_line(below, boxes, [above], self.picture, nothing))
        self.assertFalse(judge._is_second_line(below, boxes, [above], self.picture, old))  # it was there before
        self.assertFalse(judge._is_second_line(below, boxes, [], self.picture, nothing))   # and there is no text above it

    def test_a_translation_in_a_wrong_place_is_still_reported(self):
        self.label((100, 160), (92, 212), 150, 0)
        told = []
        rect = 100, 20, 160, 40
        region = judge._reach(N(rect=rect), self.picture, [rect])
        judge._place(N(text="設定", ink=rect, rect=rect), self.picture[region[1]:region[3], region[0]:region[2]], region, told.append)
        self.assertEqual(len(told), 1)

    def test_a_dark_corner_of_the_cover_is_no_letter(self):
        """アドオン was 0 pixels off, but the light and dark shapes behind it were counted as letters."""
        for off, expected in ((0, 0), (6, 1), (-6, 1)):
            self.picture[:] = 0
            self.label((60, 200), (100 + off, 160 + off), 200, 0)
            shade = np.clip((np.arange(60, 95) - 60) * 6 + 5, 0, 200)
            self.picture[16:44, 60:95, :3] = shade[None, :, None]  # gets lighter slowly
            told, rect = [], (100, 20, 158, 40)
            region = judge._reach(N(rect=rect), self.picture, [rect])
            judge._place(N(text="アドオン", ink=rect, rect=rect), self.picture[region[1]:region[3], region[0]:region[2]], region, told.append)
            self.assertEqual(len(told), expected, (off, told))

    def test_five_pixels_are_too_many(self):
        for shift, times in ((0, 0), (3, 0), (5, 1), (-5, 1)):
            self.setUp()
            self.label((100, 160), (72 + shift, 191 + shift), 150, 0)
            told, rect = [], (100, 20, 160, 40)
            region = judge._reach(N(rect=rect), self.picture, [rect])
            judge._place(N(text="設定", ink=rect, rect=rect), self.picture[region[1]:region[3], region[0]:region[2]], region, told.append)
            self.assertEqual(len(told), times, (shift, told))


if __name__ == "__main__":
    unittest.main()
