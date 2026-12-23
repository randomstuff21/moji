"""Tests must never use the real settings folder or the real mouse."""
import tests  # first: a temporary settings folder, and hands off the mouse

import ctypes
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PyQt6.QtCore import QPoint
from PyQt6.QtGui import QCursor

from meikipop.config import config as settings
from meikipop.gui import ui_theme
from meikipop.translate import offline
from meikipop.utils import downloads, logger
from meikipop.utils.paths import paths


class TestSafeSetup(unittest.TestCase):
    def test_every_file_is_in_the_temporary_folder(self):
        files = downloads.moji_files()
        for path in (settings.CONFIG_PATH, settings.DICT_PATH, logger.LOG_PATH, offline.BASE_DIR, paths.cache_dir,
                     ui_theme.paths.data_dir, files.data_dir, files.config_dir, files.cache_dir):
            self.assertEqual(os.path.commonpath([tests.FOLDER, str(path)]), tests.FOLDER)
        with mock.patch.object(downloads, "MojiFiles") as made:
            downloads.moji_files()
        self.assertIsNone(made.call_args.args[3])  # models that other programs on this PC share

    def test_saving_writes_only_there(self):
        settings.config.save()
        self.addCleanup(os.remove, os.path.join(tests.FOLDER, "config.ini"))
        self.assertIn("config.ini", os.listdir(tests.FOLDER))

    def test_moji_itself_still_uses_the_normal_folder(self):
        """Only asks for the name of a folder that doesn't exist yet, in a pretend home."""
        with tempfile.TemporaryDirectory() as home:
            env = {k: v for k, v in os.environ.items() if k != "MOJI_DATA_DIR"}
            env.update(WIN_PD_OVERRIDE_LOCAL_APPDATA=home, HOME=home, XDG_DATA_HOME=home)
            found = subprocess.run([sys.executable, "-c", "from meikipop.utils.paths import paths; print(paths.data_dir)"],
                                   env=env, capture_output=True, text=True, timeout=60).stdout.strip()
            self.assertEqual(os.path.normcase(found), os.path.normcase(os.path.join(home, "meikipop")))

    def test_the_real_mouse_is_off_limits(self):
        with self.assertRaises(AssertionError):
            QCursor.setPos(QPoint(1, 1))
        if sys.platform == "win32":
            with self.assertRaises(AssertionError):
                ctypes.windll.user32.mouse_event(2, 0, 0, 0, 0)

    def test_every_test_file_loads_the_setup_first(self):
        for path in Path(__file__).parent.glob("test_*.py"):
            first = re.search(r"^(import|from) .*", path.read_text(encoding="utf-8"), re.MULTILINE)
            with self.subTest(file=path.name):
                self.assertTrue(first and first.group().startswith("import tests"))


if __name__ == "__main__":
    unittest.main()
