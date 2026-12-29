"""A text of the game is only covered if there is a translation to read in its place."""
import tests  # first: a temporary settings folder, and hands off the mouse

import unittest
from types import SimpleNamespace as N
from unittest import mock

import requests

from meikipop.translate.offline import OfflineTranslator
from tests.test_overlay_follows import FollowCase


class TestAnswers(FollowCase):
    def test_an_answer_without_words_is_no_translation(self):
        for nothing in ("", " ", "...", "…", "「」", "—"):
            with self.subTest(nothing):
                self.worker.reset()
                self.worker.cache.clear()
                self.worker._translate = lambda texts, a=nothing: [a if t == "装備を強化する" else f"T {t}" for t in texts]
                self.look(12)
                self.assertEqual({b.original for b in self.shown if b.shown}, {"設定を変更する"})

    def test_short_answers_are_translations(self):
        self.worker._translate = lambda texts: ["A" if t == "装備を強化する" else "+5" for t in texts]
        self.look(12)
        self.assertEqual({b.translated for b in self.shown if b.shown}, {"A", "+5"})


class TestLostConnection(unittest.TestCase):
    def test_a_connection_that_was_just_closed_is_no_error(self):
        translator, tries = OfflineTranslator(), []

        def post(address, **request):
            tries.append(address)
            if len(tries) == 1:
                raise requests.ConnectionError("Remote end closed connection without response")
            return N(status_code=200)
        with mock.patch.object(translator, "_http", N(post=post)), mock.patch.object(translator, "_running", lambda: True):
            self.assertEqual(translator._post("http://127.0.0.1:1/x", json={}).status_code, 200)
        self.assertEqual(len(tries), 2)

    def test_it_only_tries_twice_and_not_when_the_translator_is_closed(self):
        translator, tries = OfflineTranslator(), []

        def post(address, **request):
            tries.append(address)
            raise requests.ConnectionError()
        for running, expected in ((True, 2), (False, 1)):
            tries.clear()
            with mock.patch.object(translator, "_http", N(post=post)), mock.patch.object(translator, "_running", lambda r=running: r):
                self.assertRaises(requests.ConnectionError, translator._post, "http://127.0.0.1:1/x")
            self.assertEqual(len(tries), expected)


if __name__ == "__main__":
    unittest.main()
