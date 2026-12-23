import tests  # first: a temporary settings folder, and hands off the mouse

import unittest
from unittest.mock import MagicMock, patch

from meikipop.translate import engines
from meikipop.translate.worker import _has_source_text, _same_text, _swap_numbers


def _resp(code, data=None):
    r = MagicMock()
    r.status_code = code
    r.json.return_value = data
    return r


class TestMicrosoft(unittest.TestCase):
    @patch("meikipop.translate.engines.requests.post")
    def test_sends_plain_strings_and_reads_results(self, post):
        post.return_value = _resp(200, [{"translations": [{"text": "Home"}]}, {"translations": [{"text": "Play"}]}])
        self.assertEqual(engines.MicrosoftFree().translate_batch(["ホーム", "プレイ"], "auto", "en"), ["Home", "Play"])
        self.assertEqual(post.call_args.kwargs["json"], ["ホーム", "プレイ"])
        self.assertEqual(post.call_args.kwargs["params"]["from"], "")
        self.assertEqual(post.call_count, 1)

    @patch("meikipop.translate.engines.requests.post")
    def test_errors(self, post):
        post.return_value = _resp(429)
        with self.assertRaises(engines.RateLimited):
            engines.MicrosoftFree().translate("あ", "ja", "en")
        post.return_value = _resp(404)
        with self.assertRaises(engines.TranslationError):
            engines.MicrosoftFree().translate("あ", "ja", "en")
        post.return_value = _resp(200, [])
        with self.assertRaises(engines.TranslationError):
            engines.MicrosoftFree().translate("あ", "ja", "en")


class TestNumbers(unittest.TestCase):
    def test_changed_number_is_not_jitter(self):
        self.assertFalse(_same_text("残り10秒です", "残り19秒です"))
        self.assertTrue(_same_text("残り10秒です", "残り19秒です", ignore_numbers=True))

    def test_swap(self):
        self.assertEqual(_swap_numbers("38日17時間", "38日16時間", "38 days 17 hours"), "38 days 16 hours")
        self.assertEqual(_swap_numbers("１０秒", "９秒", "10 seconds"), "9 seconds")
        self.assertIsNone(_swap_numbers("3人", "4人", "three people"))
        self.assertIsNone(_swap_numbers("5対5", "5対6", "5 to 5"))

    def test_skips_text_without_source_language(self):
        self.assertFalse(_has_source_text("10:02"))
        self.assertFalse(_has_source_text("NVIDIA DLSS"))
        self.assertTrue(_has_source_text("홈"))
        self.assertTrue(_has_source_text("Enterでチャット"))


if __name__ == "__main__":
    unittest.main()
