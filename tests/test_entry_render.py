import tests  # first: a temporary settings folder, and hands off the mouse

import unittest
from types import SimpleNamespace

from PyQt6.QtWidgets import QApplication

from meikipop.gui.entry_render import render_word_entry, split_furigana


_APP = QApplication.instance() or QApplication([])


class TestSplitFurigana(unittest.TestCase):
    def test_okurigana_split(self):
        self.assertEqual(
            split_furigana("見に行く", "みにいく"),
            [("見", "み"), ("に", None), ("行", "い"), ("く", None)],
        )

    def test_kana_only_or_matching_reading(self):
        self.assertEqual(split_furigana("食べる", ""), [("食べる", None)])
        self.assertEqual(split_furigana("りんご", "りんご"), [("りんご", None)])
        self.assertEqual(split_furigana("テレビ", "てれび"), [("テレビ", None)])

    def test_katakana_reading_matches_hiragana_okurigana(self):
        self.assertEqual(
            split_furigana("食べる", "タベル"),
            [("食", "た"), ("べる", None)],
        )

    def test_fallback_when_reading_cannot_align(self):
        self.assertEqual(split_furigana("今日", "きょう"), [("今日", "きょう")])
        self.assertEqual(split_furigana("大人", "おとな"), [("大人", "おとな")])


class TestRenderWordEntry(unittest.TestCase):
    def test_groups_pos_and_escapes_html(self):
        entry = SimpleNamespace(
            written_form="食べる",
            reading="たべる",
            deconjugation_process=("past",),
            freq=500,
            senses=[
                {"pos": ["v1", "vt"], "tags": ["uk"], "glosses": ["to eat <script>"]},
                {"pos": ["v1", "vt"], "tags": [], "glosses": ["to live on"]},
                {"pos": ["n"], "tags": [], "glosses": ["meal"]},
            ],
        )
        rendered, header_chars, longest_def = render_word_entry(entry)
        self.assertEqual(rendered.count("ichidan verb"), 1)
        self.assertIn("noun", rendered)
        self.assertIn("usually kana", rendered)
        self.assertIn("1.", rendered)
        self.assertIn("2.", rendered)
        self.assertIn("3.", rendered)
        self.assertNotIn("<script>", rendered)
        self.assertIn("&lt;script&gt;", rendered)
        self.assertGreater(header_chars, 0)
        self.assertGreater(longest_def, 0)


if __name__ == "__main__":
    unittest.main()
