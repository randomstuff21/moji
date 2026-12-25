"""Removing downloads. Everything happens in temporary folders; the user's real data is never used."""
import tests  # first: a temporary settings folder, and hands off the mouse

import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from PyQt6.QtWidgets import QApplication

from meikipop.config.config import config
from meikipop.gui import dialogs, downloads_page, ui_theme, uninstall
from meikipop.ocr.ocr import DEFAULT_PROVIDER, OcrProcessor
from meikipop.ocr.providers.mida_vocr6 import models as mida
from meikipop.ocr.providers.screenai import provider as screenai
from meikipop.translate import offline
from meikipop.utils import downloads
from meikipop.utils.downloads import DICTIONARY_NOTE, InUse, MojiFiles, note_downloaded_dictionary, remove_pending

MEIKI = ("models--rtr46--meiki.text.detect.v0", "models--rtr46--meiki.txt.recognition.v0")
OTHER_APP = "models--ggml-org--gemma-4-E4B-it-GGUF"


class FilesCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.data, self.hf, self.manual = self.root / "meikipop", self.root / "hf", self.root / ".config" / "screen_ai"
        self.cache = self.data / "Cache"
        for path in (
                self.data / "config.ini", self.data / "dictionary.pkl", self.data / "moji.log",
                self.cache / "ui" / "x" / "down.svg", self.cache / "translations.db",
                self.data / "screen_ai" / screenai.VERSION / "resources" / "lib.dll",
                self.data / "offline_translator" / f"engine-{offline.ENGINE_TAG}" / "llama-server.exe",
                self.data / "offline_translator" / offline.MODELS["original"].file["name"],
                self.data / "offline_translator" / "engine.log",
                self.data / "translate_models" / "ja_en" / "sentencepiece.model",
                *(self.data / "models" / "mida_vocr6" / m.filename for m in (mida.MIDA, mida.VOCR, mida.VOCR_V)),
                *(self.hf / m / "blobs" / "a" for m in MEIKI), *(self.hf / ".locks" / m / "a.lock" for m in MEIKI),
                self.hf / OTHER_APP / "blobs" / "b", self.hf / ".locks" / OTHER_APP / "b.lock",
                self.hf / "models--rtr46--something-else" / "c",
                self.manual / "resources" / "lib.dll"):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("x" * 10)
        self.files = MojiFiles(self.data, self.data, self.cache, self.hf)
        for patch in (mock.patch.object(config, "save"), mock.patch.object(config, "remove_at_next_start", ""),
                      mock.patch.object(config, "offline_download", "yes"),
                      mock.patch.object(config, "offline_quality", ""),
                      mock.patch.object(offline, "BASE_DIR", str(self.data / "offline_translator")),
                      mock.patch.object(config, "translate_enabled", False),
                      mock.patch.object(config, "ocr_provider", DEFAULT_PROVIDER),
                      mock.patch.object(ui_theme, "_icon_dir", return_value=str(self.root))):
            patch.start()
            self.addCleanup(patch.stop)

    def snapshot(self):
        return {str(p.relative_to(self.root)) for p in self.root.rglob("*") if p.is_file()}

    def others(self):
        """What must survive everything: other apps' models and the Screen AI installed by hand."""
        return {str(Path(*p)) for p in (("hf", OTHER_APP, "blobs", "b"), ("hf", ".locks", OTHER_APP, "b.lock"),
                                        ("hf", "models--rtr46--something-else", "c"),
                                        (".config", "screen_ai", "resources", "lib.dll"))}


class TestMojiFiles(FilesCase):
    def test_lists_each_download_with_its_size(self):
        found = {d.key: d.size for d in self.files.list()}
        self.assertEqual(found, {"dictionary": 10, "screen_ai": 10, "offline_original": 40, "meiki": 40, "mida": 30})
        self.assertEqual([downloads.readable_size(s) for s in (10, 77_000_000, 1_400_000_000)],
                         ["less than 1 MB", "77 MB", "1.4 GB"])

    def test_removes_only_what_was_picked(self):
        for key, gone in (("offline_original", ("offline_translator", "translate_models")), ("screen_ai", ("screen_ai",)),
                          ("mida", ("models",)), ("dictionary", ("dictionary.pkl",))):
            before = self.snapshot()
            self.files.remove(key)
            removed = before - self.snapshot()
            self.assertTrue(removed)
            for path in removed:
                self.assertIn(Path(path).parts[1], gone)
            for name in gone:
                self.assertFalse((self.data / name).exists())
        self.assertTrue((self.data / "config.ini").exists())

    def test_each_translation_model_can_be_removed_on_its_own(self):
        folder = self.data / "offline_translator"
        for level in ("best", "lightweight", "balanced"):
            (folder / offline.MODELS[level].file["name"]).write_text("x" * 10)
        names = {d.key: d.name for d in self.files.list() if d.key.startswith("offline")}
        self.assertEqual(names, {f"offline_{level}": f"Offline translator: {model.title}"
                                 for level, model in offline.MODELS.items()})
        for level in ("best", "balanced", "original"):
            self.files.remove(f"offline_{level}")
            self.assertFalse((folder / offline.MODELS[level].file["name"]).exists())
            self.assertTrue((folder / f"engine-{offline.ENGINE_TAG}").exists())  # the others need it
        self.files.remove("offline_lightweight")
        self.assertFalse(folder.exists())

    def test_only_meiki_models_leave_the_shared_folder(self):
        self.files.remove("meiki")
        left = sorted(p.name for p in self.hf.iterdir())
        self.assertEqual(left, [".locks", OTHER_APP, "models--rtr46--something-else"])
        self.assertEqual([p.name for p in (self.hf / ".locks").iterdir()], [OTHER_APP])

    def test_files_the_user_added_survive(self):
        mine = [self.data / "offline_translator" / "my notes.txt", self.data / "screen_ai" / "backup" / "a",
                self.data / "translate_models" / "xx_yy" / "a", self.data / "dictionary.pkl.bak"]
        for path in mine:
            path.parent.mkdir(exist_ok=True)
            path.write_text("mine")
        self.assertEqual(self.files.remove_all_downloads(), [])
        self.files.remove_settings_and_logs()
        for path in mine:
            self.assertTrue(path.exists(), path)

    def test_everything_leaves_only_what_belongs_to_others(self):
        self.assertEqual(self.files.remove_all_downloads(), [])
        self.assertTrue((self.data / "config.ini").exists())  # until the last step
        self.assertEqual(self.files.remove_settings_and_logs(), [])
        self.assertEqual(self.snapshot(), self.others())
        self.assertFalse(self.data.exists())

    def test_never_follows_a_link(self):
        """Even if someone linked Moji's folder to their own copy of Screen AI."""
        def link(target, at):
            if sys.platform == "win32":  # a junction needs no special rights
                subprocess.run(["cmd", "/c", "mklink", "/J", str(at), str(target)], check=True, capture_output=True)
            else:
                os.symlink(target, at)
        self.files.remove("screen_ai")
        for at, target in ((self.data / "screen_ai", self.manual.parent), (None, self.manual)):
            if at is None:
                os.rmdir(self.data / "screen_ai") if sys.platform == "win32" else os.remove(self.data / "screen_ai")
                (self.data / "screen_ai").mkdir()
                at = self.data / "screen_ai" / screenai.VERSION
            else:
                (self.manual.parent / screenai.VERSION).mkdir()
            link(target, at)
            self.files.remove("screen_ai")
            self.assertTrue((self.manual / "resources" / "lib.dll").exists())
            self.assertTrue((self.manual.parent / screenai.VERSION).exists())

    @unittest.skipUnless(sys.platform == "win32", "only Windows locks open files")
    def test_a_locked_file_means_nothing_is_deleted(self):
        before = self.snapshot()
        with open(self.data / "offline_translator" / offline.MODELS["original"].file["name"], "rb"):
            with self.assertRaises(InUse):
                self.files.remove("offline_original")
            self.assertEqual(self.snapshot(), before)
        self.files.remove("offline_original")
        self.assertFalse((self.data / "offline_translator").exists())

    def test_leftovers_of_an_interrupted_removal_are_cleaned_up(self):
        engine = self.data / "offline_translator" / f"engine-{offline.ENGINE_TAG}"
        engine.rename(str(engine) + downloads.REMOVING)
        self.files.remove("offline_original")
        self.assertFalse((self.data / "offline_translator").exists())

    def test_knows_which_dictionary_was_downloaded(self):
        path = self.data / "dictionary.pkl"
        self.assertTrue(self.files.dictionary_may_be_users())  # from before Moji kept a note
        note_downloaded_dictionary(str(path))
        self.assertFalse(self.files.dictionary_may_be_users())
        path.write_text("imported by the user")
        self.assertTrue(self.files.dictionary_may_be_users())
        (self.data / DICTIONARY_NOTE).write_text("broken")
        self.assertTrue(self.files.dictionary_may_be_users())
        path.unlink()
        self.assertFalse(self.files.dictionary_may_be_users())


class TestNextStart(FilesCase):
    def test_removes_what_was_waiting(self):
        config.remove_at_next_start = "offline,unknown"
        remove_pending(self.files)
        self.assertFalse((self.data / "offline_translator").exists())
        self.assertTrue((self.data / "screen_ai").exists())
        self.assertEqual((config.remove_at_next_start, config.offline_download), ("", "ask"))

    def test_a_removal_saved_by_an_older_version_still_happens(self):
        config.remove_at_next_start = "offline"
        remove_pending(self.files)
        self.assertFalse((self.data / "offline_translator").exists())
        self.assertEqual((config.remove_at_next_start, config.offline_download), ("", "ask"))

    def test_keeps_waiting_while_in_use(self):
        config.remove_at_next_start = "offline_original"
        with mock.patch.object(self.files, "remove", side_effect=InUse("x")), self.assertLogs(downloads.logger):
            remove_pending(self.files)
        self.assertEqual((config.remove_at_next_start, config.offline_download), ("offline_original", "yes"))


class TestPage(FilesCase):
    def setUp(self):
        super().setUp()
        self.app = QApplication.instance() or QApplication([])
        self.translator = mock.Mock()
        self.ocr = mock.Mock()
        self.ocr.release.return_value = True
        self.controller = mock.Mock()
        self.ask = mock.Mock(return_value=True)
        for patch in (mock.patch.object(downloads_page, "offline_translator", self.translator),
                      mock.patch.object(dialogs, "ask", self.ask)):
            patch.start()
            self.addCleanup(patch.stop)
        self.page = downloads_page.DownloadsPage(self.ocr, self.controller, self.files)

    def pick(self, *keys):
        for key in keys:
            self.page.checks[key][0].setChecked(True)
        self.page.remove_selected()

    def test_cancel_deletes_nothing(self):
        before = self.snapshot()
        self.assertFalse(self.page.remove_button.isEnabled())
        self.ask.return_value = False
        self.pick("offline_original", "dictionary")
        self.page.remove_everything()
        self.assertEqual(self.snapshot(), before)
        self.translator.block.assert_not_called()

    def test_stops_the_translator_before_deleting(self):
        def block():
            self.assertTrue((self.data / "offline_translator").exists())
        self.translator.block.side_effect = block
        self.pick("offline_original")
        self.controller.stop_offline_translation.assert_called_once()
        self.translator.unblock.assert_called_once_with(True)
        self.assertNotIn("offline_original", self.page.checks)

    def test_translation_stays_on_when_another_model_is_left(self):
        (self.data / "offline_translator" / offline.MODELS["balanced"].file["name"]).write_text("x")
        self.page.refresh()
        self.pick("offline_original")
        self.controller.stop_offline_translation.assert_not_called()
        self.translator.block.assert_called_once()

    def test_warns_about_imported_dictionaries(self):
        self.pick("dictionary")
        self.assertIn("imported", self.ask.call_args.args[1])
        path = self.data / "dictionary.pkl"
        path.write_text("downloaded")
        note_downloaded_dictionary(str(path))
        self.page.refresh()
        self.pick("dictionary")
        self.assertNotIn("imported", self.ask.call_args.args[1])

    def test_in_use_is_offered_for_the_next_start(self):
        for answers, waiting in (((True, False), ""), ((True, True), "screen_ai")):
            self.ask.side_effect = answers
            with mock.patch.object(self.files, "remove", side_effect=InUse("x")), \
                    self.assertLogs(downloads_page.logger):
                self.pick("screen_ai")
            self.assertEqual(config.remove_at_next_start, waiting)
            self.assertIn("next time it starts", self.ask.call_args.args[1])
            self.ocr.start_loading.assert_called()  # recognition goes on until then
        self.assertTrue((self.data / "screen_ai").exists())

    def test_everything_is_left_to_a_new_copy(self):
        before = self.snapshot()
        with mock.patch.object(downloads_page.subprocess, "Popen") as popen, \
                mock.patch.object(downloads_page.QTimer, "singleShot"):
            self.page.remove_everything()
        self.assertIn("API keys", self.ask.call_args.args[1])
        self.assertEqual(popen.call_args.args[0][-3:], ["remove-everything", "--wait-for", str(os.getpid())])
        self.assertEqual(self.snapshot(), before)


class TestUninstall(FilesCase):
    def setUp(self):
        super().setUp()
        self.app = QApplication.instance() or QApplication([])
        self.ask = mock.Mock()
        self.tell = mock.Mock()
        for patch in (mock.patch.object(dialogs, "ask", self.ask), mock.patch.object(dialogs, "tell", self.tell),
                      mock.patch.object(uninstall, "close_log")):
            patch.start()
            self.addCleanup(patch.stop)

    def test_asks_when_started_by_hand(self):
        before = self.snapshot()
        self.ask.return_value = False
        uninstall.run(None, self.files)
        self.assertEqual(self.snapshot(), before)

    def test_removes_everything_after_moji_closed(self):
        with mock.patch.object(uninstall, "wait_for_exit") as wait:
            uninstall.run(1234, self.files)
        wait.assert_called_once_with(1234)
        self.assertEqual(self.snapshot(), self.others())
        self.assertEqual(self.tell.call_args.args[0], "Everything was removed")
        self.assertFalse(self.tell.call_args.kwargs["take_focus"])

    def test_settings_stay_if_something_is_in_use(self):
        self.ask.return_value = False
        with mock.patch.object(uninstall, "wait_for_exit"), \
                mock.patch.object(self.files, "remove_all_downloads", return_value=["Dictionary"]):
            uninstall.run(1234, self.files)
        self.assertTrue((self.data / "config.ini").exists())


class TestStopping(FilesCase):
    def test_translator_stops_a_download(self):
        started, translator = threading.Event(), offline.OfflineTranslator()

        def install(t):
            started.set()
            if not t._cancel.wait(5):
                raise AssertionError("was not cancelled")
            raise offline._Cancelled()
        with mock.patch.object(offline.OfflineTranslator, "_install", install):
            translator.download()
            started.wait(5)
            translator.block()
            self.assertFalse(translator._thread.is_alive())
            translator.download()  # ignored while blocked
            self.assertFalse(translator._thread.is_alive())
            self.assertEqual(translator.status(), offline.NOT_DOWNLOADED)
        self.files.remove("offline_original")
        translator.unblock(True)
        self.assertEqual(config.offline_download, "ask")

    def test_ocr_lets_go_of_only_that_engine(self):
        class Engine:
            NAME = DEFAULT_PROVIDER
        with mock.patch.object(OcrProcessor, "_discover_providers", return_value={DEFAULT_PROVIDER: Engine}):
            ocr = OcrProcessor(mock.Mock(), mock.Mock())
        ocr.ocr_backend = Engine()
        self.assertFalse(ocr.release("meikiocr (local)"))
        self.assertIsNotNone(ocr.ocr_backend)
        self.assertTrue(ocr.release(DEFAULT_PROVIDER))
        self.assertIsNone(ocr.ocr_backend)


if __name__ == "__main__":
    unittest.main()
