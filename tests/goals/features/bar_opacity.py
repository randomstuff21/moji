"""Goal "bar_opacity": the bar can be see-through, from 10% to 100%. It is fully visible while the mouse is over it."""
import tests  # first: a temporary settings folder, and hands off the mouse

import unittest
from unittest import mock

from PyQt6.QtCore import QEvent, QPointF, Qt
from PyQt6.QtGui import QEnterEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QSlider

from meikipop.config.config import config
from meikipop.gui.settings_dialog import SettingsDialog
from tests.goals.features.fresh import FreshMoji


class TestOpacity(FreshMoji):
    def settings(self):
        dialog = SettingsDialog(mock.MagicMock(available_providers={}), mock.MagicMock(), mock.MagicMock(), mock.MagicMock(), self.tray,
                                translate_controller=self.controller)
        self.addCleanup(dialog.deleteLater)
        dialog.show()
        return dialog, next(s for s in dialog.findChildren(QSlider) if s.accessibleName() == "Bar Opacity")

    def mouse(self, window, over):
        event = QEnterEvent(QPointF(20, 20), QPointF(20, 20), QPointF(window.pos())) if over else QEvent(QEvent.Type.Leave)
        QApplication.sendEvent(window, event)

    def assertBrightness(self, window, percent):
        end = 40
        while abs(window.windowOpacity() - percent / 100) > 0.01 and end:
            QTest.qWait(20)
            end -= 1
        self.assertAlmostEqual(window.windowOpacity(), percent / 100, delta=0.01)

    def test_the_slider_goes_from_10_to_100_and_shows_it_live(self):
        dialog, slider = self.settings()
        self.assertEqual((slider.minimum(), slider.maximum(), slider.value()), (10, 100, 100))
        for value in (60, 10, 35):
            slider.setValue(value)
            self.assertAlmostEqual(self.control.bar.windowOpacity(), value / 100, delta=0.01)
        dialog.save_and_accept()
        self.assertBrightness(self.control.bar, 35)
        self.restart()
        self.assertEqual(config.control_bar_opacity, 35)
        self.assertBrightness(self.control.bar, 35)
        self.control.toggle_hidden()
        self.assertBrightness(self.control.tab, 35)

    def test_closing_settings_without_saving_changes_nothing(self):
        dialog, slider = self.settings()
        slider.setValue(20)
        dialog.reject()
        self.assertEqual(config.control_bar_opacity, 100)
        self.assertBrightness(self.control.bar, 100)

    def test_fades_to_full_brightness_under_the_mouse(self):
        config.control_bar_opacity = 30
        self.control.refresh()
        self.assertBrightness(self.control.bar, 30)
        self.mouse(self.control.bar, over=True)
        seen = set()
        for _ in range(60):
            seen.add(round(self.control.bar.windowOpacity(), 2))
            QTest.qWait(5)
        self.assertGreater(len(seen), 3, "it jumps instead of fading")
        self.assertBrightness(self.control.bar, 100)
        self.control.refresh()  # as after a click
        self.assertBrightness(self.control.bar, 100)
        self.mouse(self.control.bar, over=False)
        self.assertBrightness(self.control.bar, 30)

    def test_stays_bright_while_a_list_is_open(self):
        config.control_bar_opacity, config.translate_enabled = 30, True
        self.control.refresh()
        self.mouse(self.control.bar, over=True)
        self.click(self.control.bar.source)
        self.mouse(self.control.bar, over=False)  # the mouse goes to the list
        QTest.qWait(250)
        self.assertBrightness(self.control.bar, 100)
        self.control.menu.close()
        self.assertBrightness(self.control.bar, 30)


if __name__ == "__main__":
    unittest.main()
