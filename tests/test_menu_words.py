"""The usual words of menus are known without asking the offline translator."""
import tests  # first: a temporary settings folder, and hands off the mouse

import unittest
from collections import Counter
from types import SimpleNamespace as N
from unittest import mock

from meikipop.config.config import config
from meikipop.translate import menu_words, worker as worker_module
from meikipop.translate.engines import MicrosoftFree, Offline


class TestWords(unittest.TestCase):
    def test_usual_labels(self):
        for text, source, english in (("常规", "zh", "General"), ("語言", "zh", "Language"), ("はじめから", "ja", "New Game"),
                                      ("전체 화면", "ko", "Fullscreen"), ("設定", "auto", "Settings")):
            self.assertEqual(menu_words.translation(text, source, "en"), english)

    def test_the_start_of_a_race(self):
        for text, source, english in (("预备!", "zh", "Ready!"), ("いちについて！", "ja", "On Your Marks!"), ("레디!", "ko", "Ready!"), ("开始", "zh", "Start")):
            self.assertEqual(menu_words.translation(text, source, "en"), english)

    def test_dots_and_colons_stay(self):
        self.assertEqual(menu_words.translation("自定义...", "zh", "en"), "Custom...")
        self.assertEqual(menu_words.translation("言語：", "ja", "en"), "Language:")
        self.assertEqual(menu_words.translation("読み込み中…", "ja", "en"), "Loading...")

    def test_only_whole_labels_into_english(self):
        for text, source, target in (("設定を変更する", "ja", "en"), ("开始！", "zh", "en"), ("設定", "ja", "es"), ("설정", "ja", "en"), ("", "auto", "en")):
            self.assertEqual(menu_words.translation(text, source, target), "")

    def test_the_list_has_no_word_twice(self):
        for column in (1, 2, 3):
            words = Counter(w.replace("_", "") for line in menu_words._WORDS.strip().splitlines()
                            for w in {x.replace("_", "") for x in line.split("|")[column].split()})
            self.assertEqual([w for w, n in words.items() if n > 1], [])
        self.assertTrue(all(len(line.split("|")) == 4 for line in menu_words._WORDS.strip().splitlines()))


class TestWorker(unittest.TestCase):
    def known(self, engine):
        worker = worker_module.TranslateWorker(N(running=False), N(ocr_lock=None, ocr_backend=None))
        with mock.patch.object(config, "translate_engine", engine), mock.patch.object(config, "translate_source_lang", "zh"), \
                mock.patch.object(config, "translate_target_lang", "en"), \
                mock.patch.object(worker_module.remembered_translations, "get_many", lambda keys: {}):
            return worker._known_translation(worker._key("常规"))

    def test_only_the_offline_translator_uses_them(self):
        self.assertEqual(self.known(Offline.NAME), "General")
        self.assertEqual(self.known(MicrosoftFree.NAME), "")
