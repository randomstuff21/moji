import tests  # first: a temporary settings folder, and hands off the mouse

import unittest
from types import SimpleNamespace
from unittest import mock

from PyQt6.QtCore import QPoint, QRect, Qt, QTimer
from PyQt6.QtGui import QAction
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from meikipop.config.config import Config, config
from meikipop.gui.region_selector import RegionSelector
from meikipop.gui.tray import TrayIcon
from meikipop.screenshot import screenmanager
from meikipop.screenshot.screenmanager import ScreenManager

_APP = QApplication.instance() or QApplication([])

ALL, SCREEN_1, SCREEN_2 = [{"left": 0, "top": 0, "width": w, "height": 1000} for w in (3000, 2000, 1001)]


class TestScanArea(unittest.TestCase):
    def setUp(self):
        self.addCleanup(setattr, config, "scan_region", config.scan_region)
        for patcher in (mock.patch.object(screenmanager, "mss"), mock.patch.object(config, "save")):
            started = patcher.start()
            self.addCleanup(patcher.stop)
            if patcher.attribute == "mss":
                started.mss.return_value.__enter__.return_value.monitors = [ALL, SCREEN_1, SCREEN_2]
            else:
                self.save = started

    def start(self, saved, box=None):
        config.scan_region = saved
        with mock.patch.object(RegionSelector, "get_region", return_value=box) as self.asked:
            return ScreenManager(SimpleNamespace(), SimpleNamespace())

    def assert_fell_back(self, manager, saved):
        self.assertEqual(manager.monitor, SCREEN_1)
        self.assertEqual(manager.scan_area, "1")
        self.assertEqual(config.scan_region, saved)
        self.save.assert_not_called()

    def test_new_users_scan_the_full_screen_without_drawing_a_box(self):
        manager = self.start(Config._SCHEMA["Settings"]["scan_region"])
        self.asked.assert_not_called()
        self.assertEqual(manager.monitor, SCREEN_1)

    def test_cancelled_box_falls_back_to_the_full_screen(self):
        self.assert_fell_back(self.start("region", None), "region")

    def test_too_small_box_falls_back_to_the_full_screen(self):
        for size in ((1, 1), (500, 9), (9, 500)):
            with self.subTest(size=size):
                self.assert_fell_back(self.start("region", QRect(5, 5, *size)), "region")

    def test_unplugged_screen_falls_back_to_the_main_one(self):
        self.assert_fell_back(self.start("7"), "7")

    def test_drawn_box_and_saved_screens_still_work(self):
        manager = self.start("region", QRect(5, 6, 300, 40))
        self.assertEqual(manager.get_scan_geometry(), (5, 6, 300, 40))
        self.assertEqual(manager.scan_area, "region")
        self.assertEqual(self.start("2").monitor, SCREEN_2)
        self.assertEqual(self.start("0").monitor, ALL)

    def test_cancelling_from_the_tray_keeps_the_current_area(self):
        manager = self.start("2")
        for box in (None, QRect(5, 5, 1, 1)):
            with mock.patch.object(RegionSelector, "get_region", return_value=box):
                self.assertFalse(manager.set_scan_region())
            self.assertEqual((manager.monitor, manager.scan_area), (SCREEN_2, "2"))

    def test_tray_ticks_the_area_in_use_and_can_save_it(self):
        manager = self.start("region", None)
        actions = []
        for data in ("region", 0, 1, 2):
            action = QAction()
            action.setCheckable(True)
            action.setData(data)
            actions.append(action)
        tray = SimpleNamespace(screen_manager=manager, scan_area_actions=actions)
        TrayIcon.update_scan_area_check(tray)
        self.assertEqual([a.data() for a in actions if a.isChecked()], [1])
        TrayIcon._on_scan_area_selected(tray, actions[2])
        self.assertEqual(config.scan_region, "1")
        self.save.assert_called_once()

    def test_real_selection_window_with_escape_and_a_single_click(self):
        def press_escape(window):
            QTest.keyClick(window, Qt.Key.Key_Escape)

        def click(window):
            QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=QPoint(50, 50))

        for act in (press_escape, click):
            with self.subTest(act=act.__name__):
                config.scan_region = "region"
                QTimer.singleShot(100, lambda: act(_APP.activeModalWidget()))
                with mock.patch("meikipop.gui.region_selector.InputLoop.get_mouse_pos", return_value=(50, 50)):
                    self.assert_fell_back(ScreenManager(SimpleNamespace(), SimpleNamespace()), "region")


if __name__ == "__main__":
    unittest.main()
