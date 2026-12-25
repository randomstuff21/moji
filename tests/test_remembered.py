import tests  # first: a temporary settings folder, and hands off the mouse

import os
import tempfile
import threading
import unittest
from types import SimpleNamespace as N
from unittest import mock

from meikipop.config.config import config
from meikipop.translate import remembered as module, worker as worker_module
from meikipop.translate.remembered import RememberedTranslations
from meikipop.translate.worker import TranslateWorker


def key(text, engine="Offline: balanced", target="en"):
    return engine, "auto", target, text


class TestRemembered(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.path = os.path.join(folder.name, "Cache", "translations.db")
        self.saved = self.open()

    def open(self):
        saved = RememberedTranslations(self.path)
        self.addCleanup(saved.close)
        return saved

    def test_is_there_after_a_restart_and_only_for_the_same_translator_and_language(self):
        self.saved.add({key("装備"): "Equipment", key("道具"): "Items"})
        self.saved.close()
        again = self.open()
        self.assertEqual(again.get(key("装備")), "Equipment")
        for other in (key("武器"), key("装備", target="de"), key("装備", engine="Offline: best")):
            self.assertEqual(again.get(other), "")
        self.assertEqual(again.get_many([key("装備"), key("地図"), key("長" * 61)]), {key("装備"): "Equipment"})

    def test_only_short_good_translations_and_not_too_many(self):
        self.saved.add({key("長" * 61): "Long", key("失敗"): "⚠ Error", key("空"): "", key("装備"): "Equipment"})
        self.assertEqual(self.saved.count(), 1)
        with mock.patch.object(module, "MOST", 1000):
            for i in range(4):
                self.saved.add({key(f"{i}-{n}"): "x" for n in range(501)})
        self.assertLessEqual(self.saved.count(), 1000)
        self.assertEqual(self.saved.get(key("3-500")), "x")

    def test_clearing_leaves_nothing_in_the_file(self):
        self.saved.add({key("装備"): "SecretEquipment"})
        self.saved.clear()
        self.assertEqual((self.saved.count(), self.saved.get(key("装備"))), (0, ""))
        self.saved.close()
        with open(self.path, "rb") as f:
            self.assertNotIn(b"SecretEquipment", f.read())

    def test_a_damaged_file_is_replaced_and_an_impossible_one_is_ignored(self):
        os.makedirs(os.path.dirname(self.path))
        with open(self.path, "wb") as f:
            f.write(b"This is no database at all. " * 100)
        self.saved.add({key("装備"): "Equipment"})
        self.assertEqual(self.saved.get(key("装備")), "Equipment")
        impossible = RememberedTranslations(os.path.dirname(self.path))  # a folder
        impossible.add({key("装備"): "Equipment"})
        self.assertEqual((impossible.get(key("装備")), impossible.count()), ("", 0))
        impossible.clear()

    def test_the_translator_is_not_asked_again_after_a_restart(self):
        asked = []

        def translate_batch(texts, *_):
            asked.extend(texts)
            return [f"T {t}" for t in texts]
        engine = N(translate_batch=translate_batch)

        def worker():
            return TranslateWorker(N(running=False), N(ocr_lock=threading.Lock(), ocr_backend=None))
        with mock.patch.object(worker_module, "remembered_translations", self.saved), \
                mock.patch.object(worker_module, "get_engine", lambda name: engine), mock.patch.object(config, "translate_area", "1"):
            self.assertEqual(worker()._translate(["装備", "道具"]), ["T 装備", "T 道具"])
            second = worker()
            self.assertEqual(second._translate(["装備", "武器"]), ["T 装備", "T 武器"])
            self.assertEqual(asked, ["装備", "道具", "武器"])
            self.saved.clear()
            second.forget_translations()
            second._translate(["装備"])
            self.assertEqual(asked[3:], ["装備"])


if __name__ == "__main__":
    unittest.main()
