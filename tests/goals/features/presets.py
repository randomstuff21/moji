"""Goal "presets": Game, Subtitles, Manga and Reading can be chosen in one click, and never lose the user's own changes
without warning."""
import tests  # first: a temporary settings folder, and hands off the mouse

import unittest
from unittest import mock

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest

from meikipop.config.config import config
from meikipop.gui import presets
from meikipop.gui.settings_dialog import SettingsDialog
from meikipop.translate.worker import get_translate_area
from meikipop.utils import followed_window as module
from tests.goals.features.fresh import DEFAULTS, FreshMoji

GAME, GAME_AREA = module.Window(77, r"C:\Games\Quest\quest.exe", "Quest", "Quest"), dict(left=40, top=60, width=1280, height=720)
NAMES = ["Game", "Subtitles", "Manga", "Reading"]


class TestPresets(FreshMoji):
    def setUp(self):
        super().setUp()
        self.question = self.patch(mock.patch.object(presets.dialogs, "ask", return_value=True))

    def open(self):
        dialog = SettingsDialog(mock.MagicMock(available_providers={}), mock.MagicMock(), mock.MagicMock(), mock.MagicMock(), self.tray,
                                translate_controller=self.controller)
        self.addCleanup(dialog.deleteLater)
        dialog.show()
        self.app.processEvents()
        return dialog

    def choose(self, dialog, name):
        button = dialog.presets.buttons[name]
        self.assertTrue(button.isVisible() and button.isEnabled())
        self.assertTrue(dialog.rect().contains(button.mapTo(dialog, button.rect().center())), "it has to be scrolled to")
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)

    def chosen(self, dialog):
        return [name for name, button in dialog.presets.buttons.items() if button.isChecked()]

    def test_each_is_one_click_works_at_once_and_is_visible(self):
        dialog = self.open()
        self.assertEqual(list(dialog.presets.buttons), NAMES)
        for name in NAMES:
            with self.subTest(preset=name):
                self.choose(dialog, name)
                self.assertEqual(self.chosen(dialog), [name])
                self.assertEqual(presets.current(), name)
                self.assertTrue(all(getattr(config, k) == v for k, v in presets.PRESETS[name].settings.items()))
        self.question.assert_not_called()  # nothing here was the user's own choice
        dialog.close()
        self.restart()
        self.assertEqual(self.chosen(self.open()), ["Reading"])

    def test_each_suits_its_use(self):
        self.patch(mock.patch.object(module, "windows", return_value=[GAME]))
        self.patch(mock.patch.object(module, "area_of", return_value=GAME_AREA))
        self.patch(mock.patch.object(module.FollowedWindow, "area", lambda window: GAME_AREA if window.id == GAME.id else None))
        dialog, seen = self.open(), {}
        for name in NAMES:
            self.choose(dialog, name)
            area = get_translate_area() if config.translate_enabled else None
            seen[name] = {k: getattr(config, k) for k in DEFAULTS}
            with self.subTest(preset=name):
                if name == "Game":  # the window of the game, blended in, and no popups that come up by themselves
                    self.assertEqual((config.translate_area, area), ("window", GAME_AREA))
                    self.assertEqual((config.translate_display, config.translate_style, config.auto_scan_mode), ("inplace", "blend", False))
                elif name == "Subtitles":  # only the box around them, checked as often as possible
                    self.assertTrue(area and config.translate_area == "region")
                    self.assertTrue(config.translate_hide_when_empty)
                    self.assertLess(config.translate_interval_seconds, 0.4)
                elif name == "Manga":  # easy to read on any drawing, next to vertical text, and pages stand still
                    self.assertTrue(area and config.translate_area != "region")
                    self.assertEqual((config.translate_style, config.popup_position_mode), ("solid", "flip_horizontally"))
                    self.assertGreaterEqual(config.translate_interval_seconds, 0.7)
                else:  # words under the mouse, and the text stays as it is
                    self.assertFalse(config.translate_enabled)
                    self.assertTrue(config.auto_scan_mode and config.auto_scan_mode_lookups_without_hotkey)
        for a in NAMES:
            for b in NAMES[:NAMES.index(a)]:
                self.assertGreaterEqual(sum(seen[a][k] != seen[b][k] for k in DEFAULTS), 2, f"{a} and {b} are almost the same")

    def test_own_changes_are_only_replaced_after_a_yes(self):
        config.translate_style, config.translate_font_size = "solid", 27
        dialog = self.open()
        self.assertEqual(self.chosen(dialog), [])  # none of them: it's the user's own mix
        before = {k: getattr(config, k) for k in DEFAULTS}
        self.question.return_value = False
        self.choose(dialog, "Game")
        self.question.assert_called_once()
        self.assertIn("Translation Style", self.question.call_args.args[1])  # says what would change
        self.assertEqual({k: getattr(config, k) for k in DEFAULTS}, before)
        self.assertEqual(self.chosen(dialog), [])
        self.question.return_value = True
        self.choose(dialog, "Game")
        self.assertEqual((config.translate_style, self.chosen(dialog)), ("blend", ["Game"]))
        self.assertEqual(config.translate_font_size, 27)  # Game has no opinion about it, so it stays

    def test_the_rest_of_settings_stays_and_shows_the_same(self):
        config.deepl_api_key, config.app_theme, config.hotkey, config.translate_target_lang = "test-key", "Sakura", "alt", "de"
        dialog = self.open()
        self.choose(dialog, "Manga")
        self.assertEqual((config.deepl_api_key, config.app_theme, config.hotkey, config.translate_target_lang), ("test-key", "Sakura", "alt", "de"))
        dialog.save_and_accept()  # what the dialog shows must be what was chosen, or saving would undo it
        self.assertEqual(presets.current(), "Manga")
        self.assertTrue(config.translate_enabled)

    def test_no_box_drawn_changes_nothing(self):
        dialog = self.open()
        before = {k: getattr(config, k) for k in DEFAULTS}
        self.box.return_value = None
        self.choose(dialog, "Subtitles")
        self.assertEqual({k: getattr(config, k) for k in DEFAULTS}, before)


if __name__ == "__main__":
    unittest.main()
