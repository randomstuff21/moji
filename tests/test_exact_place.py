"""The translations lie exactly where they should, on every setting of the screen's size.

Qt can only put a window on whole units of its own. At 150% that is every pixel and a half, and Qt then moved the window by a pixel
each time it was painted."""
import tests  # keep this first
import os
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QRect
from PyQt6.QtWidgets import QApplication

from meikipop.gui import translate_overlay as overlay_module

app = QApplication.instance() or QApplication([])


class Screen:
    def __init__(self, ratio, left=0):
        self.ratio, self.left = ratio, left

    def geometry(self):
        return QRect(self.left, 0, round(1920 / self.ratio), round(1080 / self.ratio))

    def devicePixelRatio(self):
        return self.ratio


class TestExactCorner(unittest.TestCase):
    def test_the_window_is_on_a_whole_pixel_and_the_rest_is_made_up_inside(self):
        for ratio in (1.0, 1.25, 1.5, 1.75, 2.0, 2.25):
            for start in (0, -1920):
                with mock.patch.object(overlay_module.QApplication, "screens", return_value=[Screen(ratio, start)]):
                    for away in range(120):
                        corner, (dx, dy) = overlay_module.exact_corner(dict(left=start + away, top=away + 3, width=640, height=360))
                        for unit, extra, wanted in ((corner.x() - start, dx, away), (corner.y(), dy, away + 3)):
                            self.assertEqual(unit * ratio, int(unit * ratio))
                            self.assertEqual(unit * ratio + extra, wanted)
                            self.assertTrue(0 <= extra < 10)

    def test_the_overlay_reaches_to_the_end_of_the_area(self):
        area = dict(left=81, top=64, width=1280, height=720)
        with mock.patch.object(overlay_module.QApplication, "screens", return_value=[Screen(1.5)]):
            overlay = overlay_module.InPlaceOverlay()
            self.addCleanup(overlay.deleteLater)
            self.addCleanup(overlay.hide)
            overlay.show_blocks(area, [])
            self.assertEqual((overlay.x(), overlay.y(), overlay.shift), (54, 42, (0, 1)))
            self.assertGreaterEqual(overlay.width() * 1.5, 1280)
            self.assertGreaterEqual(overlay.height() * 1.5, 721)
            overlay.move_to(dict(area, left=82, top=66))
            self.assertEqual((overlay.x(), overlay.y(), overlay.shift), (54, 44, (1, 0)))


if __name__ == "__main__":
    unittest.main()
