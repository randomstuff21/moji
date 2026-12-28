"""Small rules that came from menus with fancy letters over moving pictures (tests/on_screen/art_menu.py)."""
import tests  # first: a temporary settings folder, and hands off the mouse

import unittest
from types import SimpleNamespace

from PyQt6.QtGui import QFont, QPainterPath
from PyQt6.QtCore import QPointF
from PyQt6.QtWidgets import QApplication

from meikipop.gui import blend
from meikipop.ocr.providers.postprocessing import GOES_ON
from meikipop.translate.readings import UNSURE_SHORT

_APP = QApplication.instance() or QApplication([])


class TestFancyMenus(unittest.TestCase):
    def test_a_short_korean_label_is_a_whole_word(self):
        for label in ("무기고", "보고", "바다의", "지도"):
            self.assertIsNone(GOES_ON.search(label), label)
        for line in ("나는 어제 친구를", "학교에서는", "비가 오고", "剣を"):
            self.assertIsNotNone(GOES_ON.search(line), line)

    def test_a_drawing_that_looks_like_a_letter(self):
        self.assertGreater(UNSURE_SHORT[1], 0.96)  # a ladder that was read as 目

    def test_the_size_comes_from_the_width_of_the_word(self):
        font = QFont("Yu Gothic")
        font.setPixelSize(30)
        letters = QPainterPath()
        letters.addText(QPointF(0, 0), font, "装備品")
        wide = letters.boundingRect().width()
        for measured_height in (28, 60):  # the second one is wrong: something behind the word has its color
            look = SimpleNamespace(ink=(10, 10, 10 + wide, 10 + measured_height), slant=0)
            self.assertAlmostEqual(blend._size_of("装備品", look, QFont("Yu Gothic")), 30, delta=1)


if __name__ == "__main__":
    unittest.main()
