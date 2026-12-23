"""The bar at the top of the screen, clicked like a user would. Nothing is saved, and no box is really drawn."""
import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QRect, Qt
from PyQt6.QtGui import QActionGroup
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from meikipop.config.config import config
from meikipop.gui import control_bar
from meikipop.gui.control_bar import ControlBar
from meikipop.gui.region_selector import RegionSelector
from meikipop.gui.translate_overlay import TranslateController
from meikipop.gui.ui_theme import APP_THEMES
from meikipop.screenshot import screenmanager
from meikipop.screenshot.screenmanager import ScreenManager
from meikipop.translate.engines import MicrosoftFree
from meikipop.translate.worker import TranslatedBlock
from meikipop.utils import open_windows

_APP = QApplication.instance() or QApplication([])
REAL_GET_REGION = RegionSelector.get_region
SCREENS = [{"left": 0, "top": 0, "width": 2000, "height": 1000}] * 2


class TestControlBar(unittest.TestCase):
    def setUp(self):
        for name, value in dict(translate_enabled=False, translate_area="1", translate_region="", scan_region="1",
                                translate_source_lang="ja", translate_target_lang="en", app_theme="Dark",
                                translate_engine=MicrosoftFree.NAME, control_bar_hidden=False,
                                translate_display="inplace").items():
            self.patch(mock.patch.object(config, name, value))
        self.save = self.patch(mock.patch.object(config, "save"))
        self.patch(mock.patch.dict(sys.modules, {"keyboard": mock.Mock()}))
        self.patch(mock.patch.object(screenmanager, "mss")).mss.return_value.__enter__.return_value.monitors = SCREENS
        self.patch(mock.patch.object(control_bar, "screen_number_at", return_value=1))
        self.box = self.patch(mock.patch.object(RegionSelector, "get_region", return_value=QRect(5, 6, 300, 40)))
        self.worker = mock.Mock()
        self.worker.effective_engine.return_value = MicrosoftFree.NAME
        self.controller = TranslateController(self.worker, mock.Mock())
        self.screens = ScreenManager(SimpleNamespace(), SimpleNamespace())
        self.tray = mock.Mock(scan_area_action_group=QActionGroup(None))
        self.control = ControlBar(self.controller, self.screens, self.tray)
        self.bar = self.control.bar
        self.addCleanup(self.close)

    def patch(self, patcher):
        self.addCleanup(patcher.stop)
        return patcher.start()

    def close(self):
        if self.control.menu:
            self.control.menu.close()
        self.bar.hide()
        self.control.tab.hide()
        self.controller.hide_all()

    def click(self, button):
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)

    def chosen(self):
        return [b.text() for b in (self.bar.lookup, self.bar.translate, self.bar.full_screen, self.bar.region)
                if b.isChecked()]

    def test_switches_mode(self):
        self.assertEqual(self.chosen(), ["Lookup", "Full Screen"])
        self.assertFalse(self.bar.source.isEnabled())
        self.click(self.bar.translate)
        self.assertTrue(config.translate_enabled)
        self.assertEqual(self.chosen(), ["Translate", "Full Screen"])
        self.assertTrue(self.bar.source.isEnabled())
        self.worker.reset.reset_mock()
        self.click(self.bar.translate)  # already on: the translations must not blink
        self.worker.reset.assert_not_called()
        self.click(self.bar.lookup)  # right after the last click, unlike the hotkey
        self.assertFalse(config.translate_enabled)
        self.controller.shared_state.screenshot_trigger_event.set.assert_called()

    def test_follows_changes_made_elsewhere(self):
        self.controller.toggle()  # hotkey or tray
        self.assertEqual(self.chosen(), ["Translate", "Full Screen"])
        self.assertTrue(self.screens.choose_area("region"))
        self.controller.set_translating(False)
        self.assertEqual(self.chosen(), ["Lookup", "Region"])

    def test_each_mode_has_its_own_area(self):
        self.click(self.bar.region)
        self.assertEqual((self.screens.scan_area, config.scan_region, config.translate_area), ("region", "region", "1"))
        self.tray.update_scan_area_check.assert_called()
        self.click(self.bar.translate)
        self.assertEqual(self.chosen(), ["Translate", "Full Screen"])
        self.click(self.bar.region)
        self.assertEqual((config.translate_area, config.translate_region), ("region", "5,6,300,40"))
        self.click(self.bar.full_screen)
        self.assertEqual((config.translate_area, self.screens.scan_area), ("1", "region"))

    def test_no_box_drawn_changes_nothing(self):
        self.box.return_value = None
        self.click(self.bar.region)
        self.assertEqual(self.chosen(), ["Lookup", "Full Screen"])
        config.translate_area = "region"  # translate needs a box, and there is none yet
        self.click(self.bar.translate)
        self.assertEqual(self.chosen(), ["Lookup", "Full Screen"])
        self.assertFalse(config.translate_enabled)

    def test_a_declined_download_goes_back_to_lookup(self):
        def decline():
            config.translate_enabled = False
            return False
        with mock.patch.object(self.controller, "_check_offline", side_effect=decline):
            self.click(self.bar.translate)
        self.assertEqual(self.chosen(), ["Lookup", "Full Screen"])

    def test_full_screen_keeps_a_screen_picked_in_the_tray(self):
        self.screens.scan_area = config.scan_region = "0"
        self.click(self.bar.full_screen)
        self.assertEqual((self.screens.scan_area, config.scan_region), ("0", "0"))

    def test_picks_languages(self):
        self.click(self.bar.translate)
        self.worker.reset.reset_mock()
        for button, name, setting, code in ((self.bar.source, "Korean", "translate_source_lang", "ko"),
                                            (self.bar.target, "French", "translate_target_lang", "fr")):
            self.control._menu_closed = 0
            self.click(button)
            menu = self.control.menu
            self.assertEqual(len([a for a in menu.actions() if a.isChecked()]), 1)
            next(a for a in menu.actions() if a.text() == name).trigger()
            menu.close()
            self.assertEqual((getattr(config, setting), button.text()), (code, name))
            self.assertIsNone(self.control.menu)
        self.assertEqual(self.worker.reset.call_count, 2)

    def test_hides_to_a_tab_and_remembers_it(self):
        self.click(self.bar.hide_button)
        self.assertTrue(config.control_bar_hidden)
        self.save.assert_called()
        self.assertEqual((self.bar.isVisible(), self.control.tab.isVisible()), (False, True))
        self.click(self.control.tab.button)
        self.assertEqual((self.bar.isVisible(), self.control.tab.isVisible()), (True, False))
        self.controller.bar_requested.emit()  # the hotkey
        self.assertTrue(self.control.tab.isVisible())

    def test_gear_opens_settings(self):
        self.click(self.bar.settings)
        self.tray.show_settings.assert_called_once_with()

    def test_every_theme(self):
        for theme in APP_THEMES:
            config.app_theme = theme
            self.control.refresh()
            image = self.bar.grab().toImage()
            ratio = image.devicePixelRatio()
            color = image.pixelColor(int(self.bar.width() / 2 * ratio), int(14 * ratio)).name()
            self.assertEqual(color.upper(), APP_THEMES[theme]["surface"].upper())

    def test_is_centered_at_the_top(self):
        area, screen = self.control.area(), QApplication.primaryScreen().availableGeometry()
        self.assertLessEqual(abs(area.center().x() - screen.center().x()), 1)
        self.assertEqual((area.top() - screen.top(), area.height()), (10, 40))

    def test_an_error_is_shown_below_the_bar(self):
        overlay = self.controller.inplace
        screen = QApplication.primaryScreen().geometry()
        overlay.show_blocks({"left": 0, "top": 0, "width": screen.width(), "height": screen.height()},
                            [TranslatedBlock("a", "⚠ No internet", 0, 0, 0.1, 0.1)])
        image = overlay.grab().toImage()
        ratio, x = image.devicePixelRatio(), screen.center().x()
        alpha = lambda y: image.pixelColor(int((x - 280) * ratio), int(y * ratio)).alpha()
        bottom = self.control.area().bottom()
        self.assertEqual(alpha(bottom), 0)
        self.assertEqual(alpha(bottom + 22), 255)

    def test_steps_aside_while_a_box_is_drawn(self):
        seen = []
        with mock.patch.object(RegionSelector, "exec", lambda _: seen.append(self.bar.isVisible())):
            REAL_GET_REGION()
        self.assertEqual((seen, self.bar.isVisible()), ([False], True))


@unittest.skipUnless(sys.platform == "win32", "asks Windows")
class TestSeeThrough(unittest.TestCase):
    def test_our_own_bar_covers_nothing(self):
        found = open_windows.open_windows()
        if not found:
            self.skipTest("no windows are open")
        with mock.patch.object(open_windows, "see_through", {found[0].id}):
            self.assertNotIn(found[0].id, [w.id for w in open_windows.open_windows()])


if __name__ == "__main__":
    unittest.main()
