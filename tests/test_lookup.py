import tests  # first: a temporary settings folder, and hands off the mouse

import unittest

from meikipop.dictionary.lookup import normalize_long_vowels


class TestNormalizeLongVowels(unittest.TestCase):
    def test_replaces_lookalikes_between_katakana(self):
        cases = [
            ("ホ一ム", "ホーム"),
            ("ホ－ム", "ホーム"),
            ("メニュ―", "メニュー"),
            ("カｰド", "カード"),
            ("ステ~タス", "ステータス"),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.assertEqual(normalize_long_vowels(raw), expected)

    def test_preserves_kanji_one_in_compounds(self):
        self.assertEqual(normalize_long_vowels("ページ一覧"), "ページ一覧")
        self.assertEqual(normalize_long_vowels("一番"), "一番")
        self.assertEqual(normalize_long_vowels("ホーム画面で一つ"), "ホーム画面で一つ")

    def test_handles_consecutive_dashes_and_start_of_string(self):
        self.assertEqual(normalize_long_vowels("スーーパ一"), "スーーパー")
        self.assertEqual(normalize_long_vowels("一テスト"), "一テスト")
        self.assertEqual(normalize_long_vowels("ホ一一ム"), "ホーーム")

    def test_leaves_non_katakana_untouched(self):
        self.assertEqual(normalize_long_vowels("hello-world"), "hello-world")
        self.assertEqual(normalize_long_vowels("たべ-る"), "たべ-る")
        self.assertEqual(normalize_long_vowels(""), "")


if __name__ == "__main__":
    unittest.main()
