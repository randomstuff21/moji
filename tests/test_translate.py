import tests  # first: a temporary settings folder, and hands off the mouse

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import requests

from meikipop.config.config import config
from meikipop.translate import engines
from meikipop.translate.offline import detect_language
from meikipop.translate.worker import (
    TranslateWorker,
    _clean,
    _same_text,
    parse_region,
)


def _mock_response(status_code=200, json_data=None, text=""):
    resp = MagicMock()
    resp.status_code = status_code
    resp.text = text
    resp.json.return_value = json_data
    if status_code >= 400:
        resp.raise_for_status.side_effect = requests.HTTPError(f"HTTP {status_code}")
    else:
        resp.raise_for_status.return_value = None
    return resp


class TestOfflineHelpers(unittest.TestCase):
    def test_detect_language(self):
        self.assertEqual(detect_language("これはテストです"), "ja")
        self.assertEqual(detect_language("안녕하세요"), "ko")
        self.assertEqual(detect_language("你好世界"), "zh")
        self.assertEqual(detect_language("12345"), "ja")


class TestEngines(unittest.TestCase):
    def test_base_translate_batch_balances_mismatched_lines(self):
        class Dummy(engines.Engine):
            def __init__(self, reply):
                self.reply = reply

            def translate(self, text, source, target, api_key=""):
                return self.reply

        self.assertEqual(Dummy("a\nb\nc").translate_batch(["1", "2"], "ja", "en"), ["a", "b c"])
        self.assertEqual(Dummy("only one").translate_batch(["1", "2", "3"], "ja", "en"), ["only one", "", ""])

    @patch("meikipop.translate.engines.requests.get")
    def test_google_free_raises_rate_limited_on_429(self, mock_get):
        mock_get.return_value = _mock_response(429)
        with self.assertRaises(engines.RateLimited):
            engines.GoogleFree().translate("テスト", "ja", "en")

    @patch("meikipop.translate.engines.requests.post")
    def test_deepl_selects_free_host_and_parses_batch(self, mock_post):
        mock_post.return_value = _mock_response(
            200, {"translations": [{"text": "Hello"}, {"text": "World"}]}
        )
        out = engines.DeepL().translate_batch(["こんにちは", "世界"], "ja", "en", api_key="abc:fx")
        self.assertEqual(out, ["Hello", "World"])
        called_url = mock_post.call_args.args[0]
        self.assertTrue(called_url.startswith("https://api-free.deepl.com/"))

    @patch("meikipop.translate.engines.requests.post")
    def test_local_ai_strips_think_tags_and_parses_numbered_lines(self, mock_post):
        mock_post.return_value = _mock_response(
            200,
            {
                "choices": [
                    {
                        "message": {
                            "content": "<think>reasoning</think>\n1. Watch out!\n2. Run!"
                        }
                    }
                ]
            },
        )
        out = engines.LocalAI().translate_batch(["気をつけろ", "逃げろ"], "ja", "en")
        self.assertEqual(out, ["Watch out!", "Run!"])


class TestWorkerHelpers(unittest.TestCase):
    def test_parse_region(self):
        self.assertEqual(parse_region("10,20,300,150"), {"left": 10, "top": 20, "width": 300, "height": 150})
        self.assertIsNone(parse_region("10,20,3,150"))
        self.assertIsNone(parse_region("bad"))

    def test_clean_joins_cjk_lines_without_spaces(self):
        self.assertEqual(_clean("ホ一ム\n画面"), "ホーム画面")
        self.assertEqual(_clean("Hello\nWorld"), "Hello World")

    def test_same_text_tolerates_small_ocr_jitter(self):
        self.assertTrue(_same_text("こんにちは世界！", "こんにちは世界!"))
        self.assertFalse(_same_text("こんにちは", "さようなら"))

    def test_effective_engine_fallbacks(self):
        orig_area = config.translate_area
        orig_engine = config.translate_engine
        orig_local = config.local_ai_enabled
        try:
            config.translate_area = "1"
            config.translate_engine = engines.GoogleFree.NAME
            self.assertEqual(TranslateWorker.effective_engine(), engines.MicrosoftFree.NAME)

            config.translate_area = "region"
            config.translate_engine = engines.LocalAI.NAME
            config.local_ai_enabled = False
            self.assertEqual(TranslateWorker.effective_engine(), engines.Offline.NAME)

            config.local_ai_enabled = True
            self.assertEqual(TranslateWorker.effective_engine(), engines.LocalAI.NAME)

            config.translate_engine = "Some Removed Engine"
            self.assertEqual(TranslateWorker.effective_engine(), engines.MicrosoftFree.NAME)
        finally:
            config.translate_area = orig_area
            config.translate_engine = orig_engine
            config.local_ai_enabled = orig_local

    @patch("meikipop.translate.worker.get_engine")
    def test_worker_rate_limit_backoff_and_banner(self, mock_get_engine):
        fake = MagicMock()
        fake.translate_batch.side_effect = engines.RateLimited("limited")
        mock_get_engine.return_value = fake

        orig_area = config.translate_area
        orig_engine = config.translate_engine
        try:
            config.translate_area = "region"
            config.translate_engine = engines.GoogleFree.NAME
            worker = TranslateWorker(SimpleNamespace(running=False), MagicMock())
            out = worker._translate(["テスト", "次"])
            self.assertTrue(out[0].startswith("⚠ limited"))
            self.assertEqual(worker.backoff, 30)
            self.assertGreater(worker.blocked_until, 0)
            self.assertNotIn((engines.GoogleFree.NAME, config.translate_source_lang, config.translate_target_lang, "テスト"), worker.cache)
        finally:
            config.translate_area = orig_area
            config.translate_engine = orig_engine


if __name__ == "__main__":
    unittest.main()
