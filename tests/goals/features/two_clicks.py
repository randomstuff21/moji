"""Goal "two clicks": someone who opens Moji for the first time starts translating with two actions on the bar.
Drawing a box counts as one. Nothing is prepared, so every setting has the value that a new user gets."""
import tests  # first: a temporary settings folder, and hands off the mouse

import sys
import unittest
from types import SimpleNamespace
from unittest import mock

from PyQt6.QtCore import QRect, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from meikipop.config.config import Config, config
from meikipop.gui.control_bar import ControlBar
from meikipop.gui.region_selector import RegionSelector
from meikipop.gui.translate_overlay import TranslateController
from meikipop.gui.tray import TrayIcon
from meikipop.screenshot import screenmanager
from meikipop.screenshot.screenmanager import ScreenManager
from meikipop.translate.worker import TranslateWorker, get_translate_area

_APP = QApplication.instance() or QApplication([])
SCREENS = [{"left": 0, "top": 0, "width": 2000, "height": 1000}] * 2


class TestTwoClicks(unittest.TestCase):
    def setUp(self):
        defaults = {name: value for group in Config._SCHEMA.values() for name, value in group.items()}
        for name, value in {**defaults, "is_enabled": True}.items():
            self.patch(mock.patch.object(config, name, value))
        self.patch(mock.patch.object(config, "save"))
        self.patch(mock.patch.dict(sys.modules, {"keyboard": mock.Mock()}))
        self.patch(mock.patch.object(screenmanager, "mss")).mss.return_value.__enter__.return_value.monitors = SCREENS
        self.actions = 0
        self.patch(mock.patch.object(RegionSelector, "get_region", side_effect=self.draw_a_box))
        worker = mock.Mock(effective_engine=TranslateWorker.effective_engine)
        self.controller = TranslateController(worker, mock.Mock())
        screens = ScreenManager(SimpleNamespace(), SimpleNamespace())
        with mock.patch.object(TrayIcon, "prevent_ghost_icon_on_win"):
            self.tray = TrayIcon(screens, mock.Mock(available_providers={}), mock.Mock(), mock.Mock(), mock.Mock(),
                                 self.controller)
        self.control = ControlBar(self.controller, screens, self.tray)
        self.addCleanup(self.close)

    def patch(self, patcher):
        self.addCleanup(patcher.stop)
        return patcher.start()

    def close(self):
        self.control.bar.hide()
        self.control.tab.hide()
        self.controller.hide_all()
        self.tray.hide()

    def draw_a_box(self):
        self.actions += 1
        return QRect(5, 6, 300, 40)

    def click(self, name):
        button = next(b for b in self.control.bar.findChildren(type(self.control.bar.lookup)) if b.text() == name)
        self.assertTrue(button.isVisible() and button.isEnabled(), f"{name} can't be clicked")
        self.actions += 1
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)

    def starts_with(self, area, *names):
        for name in names:
            self.click(name)
        return config.translate_enabled and (config.translate_area == "region") == (area == "region") and \
            bool(get_translate_area()) and self.actions <= 2

    def test_a_region_in_two_clicks(self):
        self.assertTrue(self.starts_with("region", "Translate"))

    def test_the_full_screen_in_two_clicks(self):
        self.assertTrue(self.starts_with("screen", "Full Screen", "Translate"),
                        f"translating: {config.translate_enabled}, area: {config.translate_area}, actions: {self.actions}")


if __name__ == "__main__":
    unittest.main()
