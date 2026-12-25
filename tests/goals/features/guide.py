"""Goal "guide": a short guide on the very first start that ends with Moji ready to translate."""
import tests  # first: a temporary settings folder, and hands off the mouse

import re
import unittest
from pathlib import Path
from unittest import mock

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QLabel, QPushButton

from meikipop.config import config as config_module
from meikipop.config.config import config
from meikipop.gui import guide
from meikipop.gui.settings_dialog import SettingsDialog
from meikipop.translate.worker import get_translate_area
from tests.goals.features.fresh import ROOT, FreshMoji


class TestGuide(FreshMoji):
    def start(self):
        super().start()
        self.guide = guide.show_on_first_start(self.controller)  # as main.py does
        self.app.processEvents()

    def close(self):
        if self.guide:
            self.guide.close()
        super().close()

    def button(self, text, window=None):
        return next(b for b in (window or self.guide).findChildren(QPushButton) if b.text() == text and b.isVisible())

    def click(self, text, window=None):
        QTest.mouseClick(self.button(text, window), Qt.MouseButton.LeftButton)

    def pages(self):
        """Every step with its text, going on with the button that a user would press."""
        seen = []
        while self.guide.isVisible():
            seen.append(" ".join(label.text() for label in self.guide.findChildren(QLabel) if label.isVisible()))
            QTest.mouseClick(self.guide.next_button, Qt.MouseButton.LeftButton)
            self.assertLess(len(seen), 9)
        return seen

    def test_opens_by_itself_on_the_first_start_and_never_again(self):
        self.assertTrue(self.guide.isVisible())
        self.pages()
        self.restart()
        self.assertIsNone(self.guide)

    def test_main_opens_it(self):
        main = (Path(ROOT) / "src" / "meikipop" / "main.py").read_text(encoding="utf-8")
        self.assertRegex(main, r"show_on_first_start\(translate_controller\)")

    def test_not_again_either_when_it_was_only_closed(self):
        self.guide.close()
        self.restart()
        self.assertIsNone(self.guide)

    def test_not_for_someone_who_already_uses_moji(self):
        path = Path(config_module.CONFIG_PATH)
        text = re.sub(r"^guide_seen.*\n", "", path.read_text(encoding="utf-8"), flags=re.M) if path.exists() else "[Settings]\nhotkey = alt\n"
        self.assertNotIn("guide_seen", text)
        path.write_text(text, encoding="utf-8")
        self.restart()
        self.assertIsNone(self.guide)

    def test_a_few_short_steps(self):
        pages = self.pages()
        self.assertTrue(2 <= len(pages) <= 4, len(pages))
        for text in pages:
            self.assertLess(len(re.sub(r"<[^>]+>", "", text).split()), 75)
            self.assertNotRegex(text, r"\b(OCR|overlay|engine|region|config)\b")

    def test_ends_ready_to_translate(self):
        self.pages()  # only the button that goes on: it must work with what is suggested
        self.assertTrue(config.translate_enabled)
        self.assertTrue(get_translate_area())
        self.assertTrue(self.control.bar.translate.isChecked())

    def test_what_was_chosen_is_used(self):
        QTest.mouseClick(self.guide.presets.buttons["Subtitles"], Qt.MouseButton.LeftButton)
        QTest.mouseClick(self.guide.next_button, Qt.MouseButton.LeftButton)
        self.guide.source.setCurrentText("Korean")
        self.guide.target.setCurrentText("German")
        self.pages()
        self.assertEqual((config.translate_source_lang, config.translate_target_lang), ("ko", "de"))
        self.assertEqual((config.translate_area, config.translate_enabled), ("region", True))
        self.box.assert_called_once()  # drew the box around the subtitles

    def test_can_be_skipped_and_then_changes_nothing(self):
        before = config.translate_enabled, config.translate_area, config.translate_style, config.translate_target_lang
        QTest.mouseClick(self.guide.presets.buttons["Manga"], Qt.MouseButton.LeftButton)
        self.click("Skip")
        self.assertFalse(self.guide.isVisible())
        self.assertEqual((config.translate_enabled, config.translate_area, config.translate_style, config.translate_target_lang), before)
        self.restart()
        self.assertIsNone(self.guide)

    def test_can_be_opened_again_from_settings(self):
        self.pages()
        dialog = SettingsDialog(mock.MagicMock(available_providers={}), mock.MagicMock(), mock.MagicMock(), mock.MagicMock(), self.tray,
                                translate_controller=self.controller)
        self.addCleanup(dialog.deleteLater)
        dialog.show()
        self.app.processEvents()
        self.click("Open the Guide", dialog)
        self.app.processEvents()
        self.guide = guide.current()
        self.assertTrue(self.guide.isVisible())
        self.assertFalse(dialog.isVisible())


if __name__ == "__main__":
    unittest.main()
