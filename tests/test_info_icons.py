"""Every "i" in Settings, clicked, hovered and used with the keyboard. Nothing is saved or downloaded."""
import tests  # first: a temporary settings folder, and hands off the mouse

import unittest
from unittest import mock

from PyQt6.QtCore import QEvent, QPoint, QPointF, Qt
from PyQt6.QtGui import QEnterEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QScrollArea

from meikipop.config.config import config
from meikipop.gui import quality_picker, settings_dialog
from meikipop.gui.info_icon import InfoBubble, InfoIcon
from meikipop.translate.engines import DeepL, GoogleCloud, Offline
from meikipop.translate.offline import MODELS


class SettingsCase(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        for name, value in (("translate_area", "region"), ("translate_display", "inplace"),
                            ("translate_engine", Offline.NAME)):
            patch = mock.patch.object(config, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        for patch in (mock.patch.object(config, "save"),
                      mock.patch.object(settings_dialog, "DownloadsPage", FakePage)):
            patch.start()
            self.addCleanup(patch.stop)
        ocr = mock.MagicMock()
        ocr.available_providers = {}
        self.dialog = settings_dialog.SettingsDialog(ocr, mock.MagicMock(), mock.MagicMock(), mock.MagicMock(),
                                                     mock.MagicMock())
        self.dialog.show()
        self.addCleanup(self.dialog.deleteLater)
        self.addCleanup(self.close_all)
        self.app.processEvents()

    def close_all(self):
        self.bubble().dismiss()
        self.dialog.quality_picker.timer.stop()
        self.dialog.hide()

    def bubble(self):
        return self.dialog.findChild(InfoBubble) or InfoBubble(self.dialog)

    def icon(self, title):
        return next(i for i in self.dialog.findChildren(InfoIcon) if i.title == title)

    def bring_into_view(self, icon):
        for i in range(self.dialog.tabs.stack.count()):
            page = self.dialog.tabs.stack.widget(i)
            if page.isAncestorOf(icon):
                self.dialog.tabs.setCurrentIndex(i)
                self.app.processEvents()
                page.findChild(QScrollArea).ensureWidgetVisible(icon, 20, 20)
                self.app.processEvents()

    def all_visible_icons(self):
        """One by one, with the choices that make each of them appear."""
        seen = set()
        for engine in (DeepL.NAME, GoogleCloud.NAME, Offline.NAME):
            combo = self.dialog.translate_engine_combo
            combo.setCurrentIndex(combo.findData(engine))
            if engine == Offline.NAME:
                self.dialog.quality_picker.timer.stop()
                self.dialog.quality_picker.cards["original"].show()
            for icon in self.dialog.findChildren(InfoIcon):
                if icon not in seen and not icon.isHidden():
                    self.bring_into_view(icon)
                    if icon.isVisible():
                        seen.add(icon)
                        yield icon


class FakePage(settings_dialog.QWidget):
    def __init__(self, *_):
        super().__init__()
        self.removed = mock.MagicMock()


class TestInfoIcons(SettingsCase):
    def test_every_icon_opens_its_own_text_and_nothing_is_cut_off(self):
        titles = []
        for icon in self.all_visible_icons():
            with self.subTest(icon.title):
                self.assertTrue(icon.isEnabled())
                self.assertEqual(icon.visibleRegion().boundingRect().size(), icon.size())
                QTest.mouseClick(icon, Qt.MouseButton.LeftButton)
                bubble = self.bubble()
                self.assertTrue(bubble.isVisible() and bubble.pinned)
                self.assertEqual((bubble.title.text(), bubble.text.text()), (icon.title, icon.text_shown))
                self.assertGreater(len(icon.text_shown), 20)
                self.assertGreaterEqual(bubble.text.height(), bubble.text.heightForWidth(bubble.text.width()))
                self.assertTrue(icon.screen().geometry().contains(bubble.geometry()))
                self.assertFalse(bubble.geometry().intersects(
                    icon.rect().translated(icon.mapToGlobal(QPoint(0, 0)))))
                titles.append(icon.title)
        for title in list(settings_dialog.HELP) + [m.title for m in MODELS.values()]:
            if title != "Magpie Compatibility":  # only on Windows
                self.assertIn(title, titles)
        self.assertEqual(len(titles), len(set(titles)))

    def test_stays_open_until_a_click_elsewhere(self):
        icon = self.icon("Look for New Text Every")
        self.bring_into_view(icon)
        for _ in range(3):
            QTest.mouseClick(icon, Qt.MouseButton.LeftButton)
            QTest.qWait(60)
            self.assertTrue(self.bubble().isVisible())
        self.app.sendEvent(icon, QEvent(QEvent.Type.Leave))
        self.assertTrue(self.bubble().isVisible())
        QTest.mouseClick(self.bubble().text, Qt.MouseButton.LeftButton)
        self.assertTrue(self.bubble().isVisible())
        QTest.mouseClick(self.dialog.tab_translate, Qt.MouseButton.LeftButton, pos=QPoint(2, 2))
        self.assertFalse(self.bubble().isVisible())
        QTest.mouseClick(icon, Qt.MouseButton.LeftButton)
        self.assertTrue(self.bubble().isVisible())

    def test_one_click_goes_straight_to_another_icon(self):
        first, second = self.icon("Look for New Text Every"), self.icon("Text Size")
        self.bring_into_view(first)
        QTest.mouseClick(first, Qt.MouseButton.LeftButton)
        QTest.mouseClick(second, Qt.MouseButton.LeftButton)
        self.assertEqual(self.bubble().title.text(), "Text Size")
        self.assertTrue(self.bubble().isVisible())

    def test_escape_closes_the_text_and_not_settings(self):
        icon = self.icon("Look for New Text Every")
        self.bring_into_view(icon)
        QTest.mouseClick(icon, Qt.MouseButton.LeftButton)
        QTest.keyClick(self.dialog, Qt.Key.Key_Escape)
        self.assertFalse(self.bubble().isVisible())
        self.assertTrue(self.dialog.isVisible())
        QTest.keyClick(self.dialog, Qt.Key.Key_Escape)
        self.assertFalse(self.dialog.isVisible())

    def test_keyboard(self):
        icon = self.icon("Look for New Text Every")
        self.bring_into_view(icon)
        self.assertTrue(icon.focusPolicy() & Qt.FocusPolicy.TabFocus)
        self.dialog.translate_interval_spin.setFocus()
        QTest.keyClick(self.dialog.translate_interval_spin, Qt.Key.Key_Tab)
        self.assertIs(self.dialog.focusWidget(), icon)
        with mock.patch.object(self.dialog, "accept") as accept:
            for key in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
                QTest.keyClick(icon, key)
                self.assertTrue(self.bubble().isVisible())
                QTest.keyClick(icon, Qt.Key.Key_Escape)
                self.assertFalse(self.bubble().isVisible())
            accept.assert_not_called()

    def test_hovering_shows_it_only_while_the_mouse_is_there(self):
        icon, other = self.icon("Look for New Text Every"), self.icon("Text Size")
        self.bring_into_view(icon)

        def enter(widget):
            self.app.sendEvent(widget, QEnterEvent(QPointF(5, 5), QPointF(5, 5), QPointF(5, 5)))
            QTest.qWait(400)
        enter(icon)
        self.assertTrue(self.bubble().isVisible())
        self.app.sendEvent(icon, QEvent(QEvent.Type.Leave))
        self.assertFalse(self.bubble().isVisible())
        QTest.mouseClick(icon, Qt.MouseButton.LeftButton)
        enter(other)  # what was clicked open is not replaced by hovering
        self.assertEqual(self.bubble().title.text(), "Look for New Text Every")

    def test_disappears_with_its_setting(self):
        QTest.mouseClick(self.icon("Text Reader"), Qt.MouseButton.LeftButton)
        self.assertTrue(self.bubble().isVisible())
        self.dialog.tabs.setCurrentIndex(3)
        QTest.qWait(80)
        self.assertFalse(self.bubble().isVisible())
        self.assertTrue(self.icon("DeepL API Key").isHidden())


class TestShowOriginal(SettingsCase):
    def test_only_with_the_panel_and_says_why(self):
        d = self.dialog
        d.translate_show_original_check.setChecked(True)
        for area, display, works in ((0, "inplace", False), (0, "box", True), (1, "box", False)):
            d.translate_area_combo.setCurrentIndex(area)
            if area == 0:
                d.translate_display_combo.setCurrentIndex(d.translate_display_combo.findData(display))
            self.assertEqual(d.translate_show_original_check.isEnabled(), works)
            self.assertEqual(d.translate_show_original_label.isEnabled(), works)
            self.assertEqual(d.translate_show_original_note.isHidden(), works)
            self.assertTrue(self.icon("Show Original Text").isEnabled())
            self.assertTrue(d.translate_show_original_check.isChecked())  # the choice isn't lost
        self.assertIn("In a Box Below", d.translate_show_original_note.text())


class TestModelCards(SettingsCase):
    def test_everything_is_visible_without_opening_the_details(self):
        cards = self.dialog.quality_picker.cards
        self.assertEqual(list(cards), ["best", "balanced", "lightweight", "original"])
        for level, card in cards.items():
            shown = " ".join(label.text() for label in card.findChildren(quality_picker.QLabel))
            for part in (quality_picker.TEXTS[level][0], "Download:", MODELS[level].memory, MODELS[level].speed):
                self.assertIn(part, shown)
            for part in ("Model:", "Maker:", "License:"):
                self.assertIn(part, card.info.text_shown)
                self.assertNotIn(part, shown)


class TestControlBarSwitch(SettingsCase):
    def save(self, before, checked):
        config.control_bar_enabled = before
        config.control_bar_hidden = True
        self.dialog.control_bar_check.setChecked(checked)
        self.dialog.save_and_accept()
        return config.control_bar_enabled, config.control_bar_hidden

    def test_turning_it_on_shows_the_bar_and_not_just_the_tab(self):
        self.addCleanup(config.__dict__.update, dict(config.__dict__))
        self.assertEqual(self.save(False, True), (True, False))
        self.assertEqual(self.save(True, True), (True, True))  # it was on already: stays as it was
        self.assertEqual(self.save(True, False), (False, True))

class TestNames(SettingsCase):
    def test_other_names_on_screen_but_the_same_ones_in_the_settings_file(self):
        combo = self.dialog.theme_combo
        self.assertEqual([combo.itemData(i) for i in range(combo.count())], list(settings_dialog.THEMES))
        self.assertLessEqual(set(settings_dialog.THEME_LABELS), set(settings_dialog.THEMES))
        self.assertEqual((config.theme_name, combo.currentData()), ("Nazeka", "Nazeka"))
        self.assertEqual(settings_dialog.LAYOUTS[self.dialog.layout_combo.currentText()], config.popup_layout)
        self.dialog._mark_as_custom()
        self.assertEqual(combo.currentData(), "Custom")


if __name__ == "__main__":
    unittest.main()
