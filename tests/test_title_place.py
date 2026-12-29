"""Translations of titles over a picture: exactly where the original's letters were, whatever drifts past them."""
import tests  # first: a temporary settings folder, and hands off the mouse

import unittest

import numpy as np
from PyQt6.QtCore import QRectF
from PyQt6.QtGui import QFont, QFontMetricsF
from PyQt6.QtWidgets import QApplication

from meikipop.gui import blend
from meikipop.translate import look as looks

WHITE, DARK = np.array([255, 255, 255.]), np.array([20, 20, 30.])


def title():
    """Four made-up letters of 40 pixels on a dark picture, from (50, 40) to (210, 80)."""
    image = np.full((130, 280, 3), 90, np.uint8)
    for i in range(4):
        x = 50 + 42 * i
        image[38:82, x - 2:x + 36] = DARK
        for part in (np.s_[40:80, x:x + 6], np.s_[40:46, x:x + 34], np.s_[74:80, x:x + 34], np.s_[56:62, x + 12:x + 34]):
            image[part] = WHITE
    return image


def ink(image):
    letters = np.zeros(image.shape[:2], bool)
    letters[38:82, 48:214] = (image[38:82, 48:214] > 200).all(axis=2)
    letters[84:92, 60:100] = (image[84:92, 60:100] > 200).all(axis=2)
    return looks._ink(image, [(48, 38, 214, 82)], letters, WHITE, DARK, np.array([90, 90, 90.]), 40)[0][0]


class TestLetters(unittest.TestCase):
    def test_a_spark_beside_the_letters_is_not_a_letter(self):
        plain = ink(title())
        self.assertEqual(plain[1::2], (40, 80))
        for rect in (np.s_[84:90, 70:86], np.s_[84:88, 70:78]):
            image = title()
            image[rect] = 250
            self.assertEqual(ink(image), plain)


class TestTwoLines(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])

    def test_two_lines_go_around_the_middle_of_the_title(self):
        box = (100, 200, 250, 250)
        patch = np.zeros((90, 190, 4), np.uint8)
        look = looks.Look([box], 50, (255, 255, 255), (20, 20, 20), outline=(0, 0, 0), ink=box, room=(100, 120, 300, 330),
                          patch=patch, patch_at=(80, 180), align="left")
        item = blend.fit("The King of all the Storms", look, 1.0, QFont("Segoe UI"))
        self.assertFalse(item.line_height)  # it needs more than one line
        self.assertAlmostEqual(item.rect.center().y(), 225, delta=1)
        self.assertTrue(QRectF(95, 120, 205, 210).contains(item.rect))

    def test_a_title_with_other_text_close_by_stays_on_one_line(self):
        box = (100, 200, 250, 250)
        font = QFont("Segoe UI")
        font.setPixelSize(36)  # it fits at 0.7 of the size, whatever fonts this PC has
        right = int(QFontMetricsF(font).horizontalAdvance("World Map")) + 104
        look = looks.Look([box], 50, (255, 255, 255), (20, 20, 20), outline=(0, 0, 0), ink=box, room=(100, 195, right, 400),
                          patch=np.zeros((90, 190, 4), np.uint8), patch_at=(80, 180), align="left")
        item = blend.fit("World Map", look, 1.0, QFont("Segoe UI"))
        self.assertTrue(item.fits and item.line_height)  # line_height: only known for a single line


if __name__ == "__main__":
    unittest.main()
