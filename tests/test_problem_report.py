import tests  # first: a temporary settings folder, and hands off the mouse

import os
import tempfile
import unittest
import zipfile
from unittest import mock

from PyQt6.QtWidgets import QApplication

from meikipop.config.config import config
from meikipop.gui import settings_dialog
from meikipop.utils import problem_report, timings
from tests.test_info_icons import FakePage

SECRETS = {"deepl_api_key": "deepl-secret:fx", "google_cloud_api_key": "google-secret",
           "local_ai_url": "http://my-server.lan/v1", "translate_window": '{"title": "Private chat"}'}


class TestProblemReport(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        self.home = os.path.join(folder.name, "Users", "Someone")
        log = os.path.join(folder.name, "moji.log")
        with open(log, "w", encoding="utf-8") as f:
            f.write(f"Loaded {self.home}\\config.ini with deepl-secret:fx\nIt broke here\n")
        patches = [mock.patch.object(problem_report, "LOG_PATH", log), mock.patch("os.path.expanduser", return_value=self.home)]
        for patch in patches + [mock.patch.object(config, key, value) for key, value in SECRETS.items()]:
            patch.start()
            self.addCleanup(patch.stop)
        timings.forget()
        self.addCleanup(timings.forget)

    def read(self, path):
        with zipfile.ZipFile(path) as z:
            return {name: z.read(name) for name in z.namelist()}

    def test_has_the_log_and_timings_but_nothing_private(self):
        for seconds in (0.2, 0.3, 1.5):
            timings.note("Translating", seconds)
        files = self.read(problem_report.save(self.folder, [(2560, 1440, 1.5)]))
        self.assertEqual(set(files), {"report.txt", "moji.log"})  # no picture
        report, log = files["report.txt"].decode(), files["moji.log"].decode()
        self.assertIn("Translating: usually 0.30 s, longest 1.50 s (3 times)", report)
        self.assertIn("2560 x 1440 at 150%", report)
        self.assertIn("It broke here", log)
        for private in (*SECRETS.values(), "Someone", "Private chat"):
            self.assertNotIn(private, report + log)

    def test_settings_adds_a_picture_only_if_the_box_is_ticked(self):
        self.app = QApplication.instance() or QApplication([])
        ocr = mock.MagicMock()
        ocr.available_providers = {}
        with mock.patch.object(settings_dialog, "DownloadsPage", FakePage):
            dialog = settings_dialog.SettingsDialog(ocr, *(mock.MagicMock() for _ in range(4)))
        self.addCleanup(dialog.deleteLater)
        self.assertFalse(dialog.report_picture_check.isChecked())
        told = []
        with mock.patch.object(settings_dialog.QFileDialog, "getExistingDirectory", return_value=self.folder), \
                mock.patch.object(settings_dialog.dialogs, "tell", lambda title, *_: told.append(title)), \
                mock.patch.object(settings_dialog.problem_report, "save", return_value="x.zip") as save:
            dialog.report_button.click()
            self.assertEqual(save.call_args.args[2], b"")
            dialog.report_picture_check.setChecked(True)
            dialog.report_button.click()
            self.assertTrue(save.call_args.args[2].startswith(b"\x89PNG"))
            save.side_effect = PermissionError
            dialog.report_button.click()
        self.assertEqual(told, ["The report is saved"] * 2 + ["The report wasn't saved"])


if __name__ == "__main__":
    unittest.main()
