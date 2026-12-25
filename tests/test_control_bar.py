"""The bar at the top of the screen, clicked like a user would. Nothing is saved, and no box is really drawn."""
import tests  # first: a temporary settings folder, and hands off the mouse

import sys
import unittest
from types import SimpleNamespace
from unittest import mock

from PyQt6.QtCore import QRect, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from meikipop.config.config import config
from meikipop.gui import control_bar
from meikipop.gui.control_bar import ControlBar
from meikipop.gui.region_selector import RegionSelector
from meikipop.gui.translate_overlay import TranslateController
from meikipop.gui.tray import TrayIcon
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
                                control_bar_enabled=True, is_enabled=True,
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
        ocr = mock.Mock(available_providers={})
        with mock.patch.object(TrayIcon, "prevent_ghost_icon_on_win"):
            self.tray = TrayIcon(self.screens, ocr, mock.Mock(), mock.Mock(), mock.Mock(), self.controller)
        self.patch(mock.patch.object(self.tray, "show_settings"))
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
        self.tray.hide()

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
        self.assertTrue(self.tray.scan_area_actions[0].isChecked())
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

    def visible(self):
        return self.bar.isVisible(), self.control.tab.isVisible()

    def color(self, widget, x, y):
        image = widget.grab().toImage()
        ratio = image.devicePixelRatio()
        return image.pixelColor(int(x * ratio), int(y * ratio)).name().upper()

    def turn(self, on):
        config.control_bar_enabled = on
        self.controller.reapply_settings()  # what Save in Settings does

    def test_turned_off_nothing_is_left(self):
        for hidden, shown in ((False, (True, False)), (True, (False, True))):
            config.control_bar_hidden = hidden
            self.turn(True)
            self.assertEqual(self.visible(), shown)
            self.turn(False)
            self.assertEqual(self.visible(), (False, False))
            self.assertTrue(self.controller.inplace.keep_clear.isNull())
            self.assertFalse(self.control.is_under_mouse())
            self.controller.bar_requested.emit()  # the hotkey must not bring it back
            self.assertEqual((self.visible(), config.control_bar_hidden), ((False, False), hidden))

    def test_the_tray_does_everything_while_the_bar_is_off(self):
        self.turn(False)
        self.assertTrue(self.tray.isVisible())
        self.tray.translate_action.trigger()
        self.assertTrue(config.translate_enabled)
        self.controller._last_hotkey_time = 0
        self.tray.translate_action.trigger()
        self.assertFalse(config.translate_enabled)
        self.tray.enable_action.trigger()
        self.assertFalse(config.is_enabled)
        self.tray.enable_action.trigger()
        self.assertTrue(config.is_enabled)
        self.tray.scan_area_actions[0].trigger()
        self.assertEqual(self.screens.scan_area, "region")
        self.assertEqual(self.visible(), (False, False))

    def test_off_at_startup(self):
        config.control_bar_enabled = False
        control = ControlBar(self.controller, self.screens, self.tray)
        self.assertEqual((control.bar.isVisible(), control.tab.isVisible()), (False, False))

    def test_pause_button(self):
        self.assertEqual((self.bar.pause.text(), self.bar.pause.isChecked()), ("Pause", False))
        place = self.control.area()
        self.click(self.bar.pause)
        self.assertFalse(config.is_enabled)
        self.assertTrue(self.tray.enable_action.isChecked())
        self.assertEqual((self.bar.pause.text(), self.bar.pause.isChecked()), ("Paused", True))
        self.assertEqual(self.control.area(), place)  # nothing jumps away from under the mouse
        corner = self.bar.pause.geometry().topLeft()
        self.assertEqual(self.color(self.bar, corner.x() + 8, corner.y() + 5), control_bar.PAUSED)
        chosen = self.bar.lookup.mapTo(self.bar, self.bar.lookup.rect().topLeft())
        self.assertNotEqual(self.color(self.bar, chosen.x() + 8, chosen.y() + 3), APP_THEMES["Dark"]["accent"])
        self.click(self.bar.pause)
        self.assertTrue(config.is_enabled)
        self.assertEqual(self.bar.pause.text(), "Pause")
        self.assertEqual(self.color(self.bar, chosen.x() + 8, chosen.y() + 3), APP_THEMES["Dark"]["accent"])

    def test_pausing_removes_the_translations(self):
        self.click(self.bar.translate)
        area = {"left": 0, "top": 0, "width": 800, "height": 600}
        blocks = [TranslatedBlock("字", "Hi", 0.1, 0.5, 0.1, 0.1)]
        self.controller._on_result(area, blocks)
        self.assertTrue(self.controller.inplace.isVisible())
        self.worker.reset.reset_mock()
        self.click(self.bar.pause)
        self.assertFalse(self.controller.inplace.isVisible())
        self.controller._on_result(area, blocks)  # was already on its way
        self.assertFalse(self.controller.inplace.isVisible())
        self.click(self.bar.pause)
        self.assertEqual(self.worker.reset.call_count, 2)  # reads and translates again
        self.controller._on_result(area, blocks)
        self.assertTrue(self.controller.inplace.isVisible())

    def test_pausing_from_the_tray_shows_on_the_bar_and_the_tab(self):
        self.tray.toggle_enabled_state()  # a click on the tray icon
        self.assertEqual(self.bar.pause.text(), "Paused")
        self.click(self.bar.hide_button)
        self.assertEqual(self.color(self.control.tab, 8, 6), control_bar.PAUSED)
        self.tray.toggle_enabled_state()
        self.assertEqual(self.color(self.control.tab, 8, 6), APP_THEMES["Dark"]["surface"])

    def test_every_theme(self):
        for theme in APP_THEMES:
            config.app_theme = theme
            self.control.refresh()
            self.assertEqual(self.color(self.bar, self.bar.width() / 2, 14), APP_THEMES[theme]["surface"].upper())

    def test_text_can_be_read_in_every_theme(self):
        def light(color):
            c = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
            c = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
            return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
        for name, t in APP_THEMES.items():
            for text, behind in (("on_accent", ("accent",)), ("text", ("bg", "surface", "field", "hover")), ("muted", ("bg", "surface", "field")),
                                 ("accent_text", ("bg", "surface", "field"))):
                for b in behind:
                    dark, bright = sorted((light(t[text]), light(t[b])))
                    self.assertGreaterEqual((bright + 0.05) / (dark + 0.05), 4.5, f"{name}: {text} on {b}")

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
