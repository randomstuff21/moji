"""The offline translator may only be downloaded after the user agreed. Nothing here touches real
data: the folder is temporary, settings are never saved, and downloading is replaced."""
import tests  # first: a temporary settings folder, and hands off the mouse

import os
import tempfile
import unittest
from unittest import mock

from PyQt6.QtWidgets import QApplication, QPushButton

from meikipop.config.config import config
from meikipop.gui import dialogs, quality_picker, translate_overlay, ui_theme
from meikipop.translate import offline
from meikipop.translate.engines import MicrosoftFree, Offline
from meikipop.translate.worker import TranslateWorker


LIGHTWEIGHT, BALANCED, ORIGINAL = (offline.MODELS[level].file["name"] for level in
                                   ("lightweight", "balanced", "original"))


class ConsentCase(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = os.path.join(folder.name, "offline_translator")
        self.engine = None
        self.translator = offline.OfflineTranslator()
        self.downloaded = []

        def download(_, spec, dest, label):
            self.downloaded.append(spec["name"])
            open(dest, "w").close()

        for patch in (
                mock.patch.object(config, "save"),
                mock.patch.object(config, "offline_download", "ask"),
                mock.patch.object(config, "offline_quality", ""),
                mock.patch.object(offline, "graphics_memory", return_value=8 * 1024 ** 3),
                mock.patch.object(config, "translate_enabled", False),
                mock.patch.object(config, "translate_engine", Offline.NAME),
                mock.patch.object(config, "translate_area", "1"),
                mock.patch.object(offline, "BASE_DIR", self.base),
                mock.patch.object(offline, "OLD_MODELS_DIR", os.path.join(folder.name, "old")),
                mock.patch.object(offline.shutil, "disk_usage", return_value=mock.Mock(free=1 << 40)),
                mock.patch.object(offline.OfflineTranslator, "_server_path", lambda _: "llama-server"),
                mock.patch.object(offline.OfflineTranslator, "_download", download),
                mock.patch.object(offline.OfflineTranslator, "_start"),
                mock.patch.object(offline.OfflineTranslator, "_watch_idle"),
                mock.patch.object(ui_theme, "_icon_dir", return_value=folder.name),  # not the real cache
                mock.patch.object(translate_overlay, "offline_translator", self.translator)):
            patch.start()
            self.addCleanup(patch.stop)

    def finish(self):
        if self.translator._thread:
            self.translator._thread.join(5)

    def install(self, name=LIGHTWEIGHT):
        os.makedirs(self.base, exist_ok=True)
        open(os.path.join(self.base, name), "w").close()


class TestTranslator(ConsentCase):
    def test_downloads_nothing_without_a_yes(self):
        for answer in ("ask", "no"):
            config.offline_download = answer
            self.assertEqual(self.translator.status(), offline.NOT_DOWNLOADED)
        self.assertIsNone(self.translator._thread)
        self.assertFalse(os.path.exists(self.base))
        self.assertEqual(self.translator.state()[0], "missing")

    def test_download_remembers_the_yes_and_does_not_start_the_engine(self):
        self.translator.download()
        self.finish()
        self.assertEqual(config.offline_download, "yes")
        self.assertEqual(self.downloaded, [LIGHTWEIGHT])
        self.assertEqual(self.translator.state()[0], "ready")
        self.translator._start.assert_not_called()

    def test_an_existing_download_starts_without_a_yes(self):
        self.install()
        self.assertNotEqual(self.translator.status(), offline.NOT_DOWNLOADED)
        self.finish()
        self.assertEqual(self.downloaded, [])
        self.translator._start.assert_called_once()

    def test_is_loaded_when_translation_turns_on_and_stays_but_downloads_nothing(self):
        translator = self.translator
        with mock.patch.object(translator, "_prepare") as prepare, mock.patch.object(translator, "usable_level", return_value=""):
            translator.keep_ready()
            prepare.assert_not_called()
            with mock.patch.object(translator, "usable_level", return_value="balanced"):
                translator.keep_ready()
                translator._thread.join()
                prepare.assert_called_once_with()
                with mock.patch.object(translator, "_running", return_value=True):
                    translator._last_used = 0
                    translator.keep_ready()
        self.assertEqual(prepare.call_count, 1)
        self.assertGreater(translator._last_used, 0)  # so _watch_idle doesn't close it

    def test_a_failed_download_is_reported(self):
        with mock.patch.object(offline.OfflineTranslator, "_install", side_effect=RuntimeError("no internet")), \
                self.assertLogs(offline.logger, "ERROR"):
            self.translator.download()
            self.finish()
        self.assertEqual(self.translator.state()[0], "failed")


class TestQuestion(ConsentCase):
    def setUp(self):
        super().setUp()
        worker = mock.Mock(effective_engine=TranslateWorker.effective_engine)
        with mock.patch.object(translate_overlay.TranslateController, "register_hotkeys"):
            self.controller = translate_overlay.TranslateController(worker)
        self.addCleanup(self.controller.mode_label.hide)
        self.addCleanup(self.controller._progress_timer.stop)
        self.question = mock.patch.object(dialogs, "ask", return_value=False).start()
        self.addCleanup(mock.patch.stopall)

    def press_shortcut(self):
        self.controller._last_hotkey_time = 0
        self.controller.toggle()

    def test_not_now_downloads_nothing_and_never_asks_again(self):
        for _ in range(3):
            self.press_shortcut()
            self.assertFalse(config.translate_enabled)
            self.assertIn("Settings > Translate", self.controller.mode_label.label.text().replace("&gt;", ">"))
        self.question.assert_called_once()
        self.assertEqual(config.offline_download, "no")
        self.assertIsNone(self.translator._thread)

    def test_translation_is_off_while_the_question_is_open(self):
        def answer(*_):
            self.assertFalse(config.translate_enabled)
            self.press_shortcut()  # must not open a second question
            return False
        self.question.side_effect = answer
        self.press_shortcut()
        self.question.assert_called_once()

    def test_yes_downloads_and_turns_translation_on(self):
        self.question.return_value = True
        self.press_shortcut()
        self.finish()
        self.assertTrue(config.translate_enabled)
        self.assertEqual(self.downloaded, [LIGHTWEIGHT])

    def test_settings_can_still_download_after_not_now(self):
        self.press_shortcut()
        self.controller.download_offline()
        self.finish()
        self.press_shortcut()
        self.assertTrue(config.translate_enabled)
        self.question.assert_called_once()

    def test_no_question_when_installed_or_with_another_engine(self):
        config.translate_engine = MicrosoftFree.NAME
        self.press_shortcut()
        self.assertTrue(config.translate_enabled)
        self.press_shortcut()
        config.translate_engine = Offline.NAME
        self.install()
        self.press_shortcut()
        self.assertTrue(config.translate_enabled)
        self.question.assert_not_called()

    def test_a_lighter_model_is_offered_when_a_game_slows_it_down_but_never_taken_by_itself(self):
        self.install(BALANCED)
        config.offline_quality, config.translate_enabled = "balanced", True
        self.assertFalse(self.translator.is_slow())
        self.translator._short_ones.extend([0.2] * 5 + [3.0] * 3)  # a few slow ones are nothing
        self.assertFalse(self.translator.is_slow())
        self.translator._short_ones.extend([3.0] * 5)
        self.assertTrue(self.translator.is_slow())
        self.controller.offer_lighter()
        self.assertIn("busy", self.question.call_args.args[1])
        self.assertIn("GB", self.question.call_args.args[1])  # says that it is a download
        self.assertEqual((config.offline_quality, self.downloaded), ("balanced", []))
        self.question.return_value = True
        self.controller.offer_lighter()
        self.finish()
        self.assertEqual((config.offline_quality, self.downloaded), ("lightweight", [LIGHTWEIGHT]))
        self.question.reset_mock()
        self.controller.offer_lighter()  # there is nothing lighter
        self.question.assert_not_called()

    def test_microsoft_is_offered_once_for_a_game_and_never_taken_by_itself(self):
        self.install(LIGHTWEIGHT)
        config.offline_quality, config.translate_enabled, config.translate_engine = "lightweight", True, Offline.NAME
        for preset, seen in (("Manga", False), ("Game", True)):
            config.preset, config.online_offer_seen = preset, seen
            self.controller.offer_online()
        self.question.assert_not_called()
        config.online_offer_seen = False
        self.controller.offer_online()
        self.assertIn("sent to Microsoft", self.question.call_args.args[1])
        self.assertFalse(self.question.call_args.kwargs["take_focus"])  # a key of the game must not answer it
        self.assertEqual(config.translate_engine, Offline.NAME)
        self.controller.offer_online()
        self.question.assert_called_once()
        config.online_offer_seen, self.question.return_value = False, True
        self.controller.offer_online()
        self.assertEqual(config.translate_engine, MicrosoftFree.NAME)

    def test_not_now_keeps_the_model_that_is_here(self):
        self.install(ORIGINAL)
        config.offline_quality = "balanced"
        self.press_shortcut()
        self.question.assert_called_once()
        self.assertTrue(config.translate_enabled)
        self.assertEqual((config.offline_quality, self.downloaded), ("original", []))

    def test_says_what_it_is(self):
        self.press_shortcut()
        title, text, yes, no = self.question.call_args.args
        self.assertEqual((yes, no), ("Download", "Not now"))
        for part in ("3.3 GB", "Lightweight", "once", "on this PC", "never sent online", "Settings > Translate"):
            self.assertIn(part, title + text)


class TestLevels(ConsentCase):
    def test_new_users_get_what_fits_their_pc(self):
        for gigabytes, level in ((0, "lightweight"), (8, "lightweight"), (12, "balanced"),
                                 (24, "balanced")):
            with mock.patch.object(offline, "graphics_memory", return_value=gigabytes * 1024 ** 3):
                self.assertEqual(self.translator.level(), level)

    def test_people_with_the_old_model_keep_it(self):
        self.install(ORIGINAL)
        self.assertEqual((self.translator.level(), self.translator.needs_download()), ("original", False))

    def test_an_old_unfinished_download_is_still_the_old_model(self):
        config.offline_download = "yes"
        self.translator.status()
        self.finish()
        self.assertEqual(self.downloaded, [ORIGINAL])

    def test_another_level_is_not_downloaded_without_a_new_yes(self):
        self.install(ORIGINAL)
        config.offline_quality = "balanced"
        self.translator.status()
        self.finish()
        self.assertEqual(self.downloaded, [])
        self.assertEqual(self.translator._working_on, "original")  # keeps translating with what is here

    def test_switches_to_the_new_level_once_it_is_downloaded(self):
        self.install(ORIGINAL)
        self.translator._loaded = "original"
        with mock.patch.object(offline.OfflineTranslator, "_running", return_value=True), \
                mock.patch.object(offline.OfflineTranslator, "stop") as stop:
            self.assertIsNone(self.translator.status())
            self.translator.download("balanced")
            self.finish()
            self.assertEqual(self.downloaded, [BALANCED])
            self.assertIsNotNone(self.translator.status())
            stop.assert_called_once()
        self.finish()
        self.assertEqual(self.translator._working_on, "balanced")

    def test_a_yes_while_the_translator_starts_is_not_lost(self):
        self.install(ORIGINAL)
        self.translator._loaded = "original"
        with mock.patch.object(offline.OfflineTranslator, "is_busy", return_value=True):
            self.translator.download("balanced")
        self.assertEqual(self.downloaded, [])
        with mock.patch.object(offline.OfflineTranslator, "_running", return_value=True):
            self.assertIsNone(self.translator.status())  # keeps translating
            self.finish()
        self.assertEqual(self.downloaded, [BALANCED])

    def test_enough_disk_space_for_the_picked_model(self):
        with mock.patch.object(offline.shutil, "disk_usage", return_value=mock.Mock(free=5e9)), \
                self.assertLogs(offline.logger, "ERROR"):
            self.translator.download("balanced")
            self.finish()
        self.assertEqual(self.downloaded, [])
        self.assertIn("6 GB of free disk space", self.translator.state("balanced")[1])
        self.assertEqual(self.translator.state("lightweight")[0], "missing")

    def test_each_model_gets_the_wording_it_understands(self):
        gemma = offline.build_request("gemma", "やめる", "English", "Around: はい")["messages"]
        self.assertEqual(gemma[1]["content"], "<context>\nAround: はい\n</context>\n\n<text>やめる</text>")
        self.assertNotIn("system", str(offline.build_request("hunyuan", "やめる", "English")))


class TestPicker(ConsentCase):
    def picker(self):
        picker = quality_picker.QualityPicker(self.translator)
        self.addCleanup(picker.timer.stop)
        return picker

    def shown(self, picker):
        return [level for level, card in picker.cards.items() if not card.isHidden()]

    def test_new_users_see_three_levels_best_first_and_one_recommendation(self):
        picker = self.picker()
        self.assertEqual(self.shown(picker), ["best", "balanced", "lightweight"])
        self.assertEqual([level for level, c in picker.cards.items() if not c.badge.isHidden()], ["lightweight"])
        self.assertEqual(picker.level(), "lightweight")

    def test_the_old_model_shows_only_for_people_who_have_it(self):
        self.install(ORIGINAL)
        picker = self.picker()
        self.assertEqual(self.shown(picker), ["best", "balanced", "lightweight", "original"])
        self.assertEqual(picker.level(), "original")
        self.assertTrue(picker.cards["original"].button.isHidden())

    def test_picking_downloads_nothing_until_the_button_is_clicked(self):
        picker = self.picker()
        picker.download.connect(self.translator.download)
        picker.cards["balanced"].radio.setChecked(True)
        self.assertEqual((picker.level(), self.downloaded), ("balanced", []))
        picker.cards["balanced"].button.click()
        self.finish()
        picker.refresh()
        self.assertEqual(self.downloaded, [BALANCED])
        self.assertEqual(config.offline_quality, "balanced")
        self.assertEqual(picker.cards["balanced"].status.text(), "Downloaded")


class TestDialog(ConsentCase):
    def test_enter_does_not_agree(self):
        dialog = dialogs.build("Title", "Text", "Download", "Not now")
        default = [b.text() for b in dialog.findChildren(QPushButton) if b.isDefault()]
        self.assertEqual(default, ["Not now"])


if __name__ == "__main__":
    unittest.main()
