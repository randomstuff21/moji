"""New users get the Moji theme. Nobody who already uses Moji sees their colors change. Settings are only read from a temporary file."""
import tests  # first: a temporary settings folder, and hands off the mouse

import os
import tempfile
import unittest
from unittest import mock

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QMenu

from meikipop.config import config as config_file
from meikipop.gui.settings_dialog import THEMES
from meikipop.gui.ui_theme import APP_THEMES, resolve_theme, style_menu

_APP = QApplication.instance() or QApplication([])


def loaded(text=None):
    """The settings that Moji would start with if this were its settings file."""
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "config.ini")
        if text is not None:
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
        with mock.patch.object(config_file, "CONFIG_PATH", path):
            fresh = object.__new__(config_file.Config)
            fresh._load()
    return fresh


class TestTheme(unittest.TestCase):
    def test_new_users_get_the_moji_theme(self):
        self.assertEqual(loaded().app_theme, "Moji")
        self.assertIs(resolve_theme("Moji"), APP_THEMES["Moji"])

    def test_a_chosen_theme_stays(self):
        for name in ("System", "Light", "Dark", "OLED Dark", "Sakura", "Midnight", "Sumi"):
            self.assertEqual(loaded(f"[Settings]\napp_theme = {name}\n").app_theme, name)

    def test_a_settings_file_from_before_there_were_themes(self):
        self.assertEqual(loaded("[Settings]\nhotkey = alt\n").app_theme, "System")

    def test_new_users_get_the_purple_popup(self):
        new = loaded()
        self.assertEqual(new.theme_name, "Moji")
        for key, value in THEMES["Moji"].items():  # the same colors as in the list in Settings
            self.assertEqual(getattr(new, key), value, key)

    def test_popup_colors_that_someone_already_has_stay(self):
        chosen = loaded("[Theme]\ntheme_name = Custom\ncolor_background = #123456\nbackground_opacity = 100\n")
        self.assertEqual((chosen.theme_name, chosen.color_background, chosen.background_opacity), ("Custom", "#123456", 100))
        for text in ("[Settings]\nhotkey = alt\n", "[Theme]\ntheme_name = Nazeka\n"):  # nothing said about the colors
            old = loaded(text)
            self.assertEqual(old.theme_name, "Nazeka")
            for key, value in THEMES["Nazeka"].items():
                self.assertEqual(getattr(old, key), value, key)

    def test_menus_inside_a_menu_look_the_same(self):
        menu = QMenu()
        inside = menu.addMenu("More")
        style_menu(menu, "Moji")
        self.assertEqual(menu.styleSheet(), inside.styleSheet())
        self.assertIn(APP_THEMES["Moji"]["surface"], menu.styleSheet())
        self.assertTrue(inside.windowFlags() & Qt.WindowType.FramelessWindowHint)


if __name__ == "__main__":
    unittest.main()
