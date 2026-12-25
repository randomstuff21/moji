"""The text reader sometimes answers with an older or Chinese form of a Japanese letter."""
import tests  # first: a temporary settings folder, and hands off the mouse

import unittest

from meikipop.ocr.interface import BoundingBox, Paragraph
from meikipop.ocr.providers.postprocessing import group_lines_into_paragraphs
from meikipop.translate.modern_kanji import CHINESE, OLDER, are_japanese, modern


class TestHeading(unittest.TestCase):
    def test_a_title_is_not_joined_with_the_smaller_line_below_it(self):
        def line(text, y, size):
            return Paragraph(text, [], BoundingBox(.1 + len(text) * size / 2000, y, len(text) * size / 1000, size / 500), False)
        title, about = line("深夜の洞窟を一人で探検する", .3, 30), line("毎週金曜日の夜九時から配信中", .37, 22)
        self.assertEqual(len(group_lines_into_paragraphs([title, about])), 2)
        self.assertEqual(len(group_lines_into_paragraphs([title, line("毎週金曜日の夜九時から配信中", .37, 29)])), 1)


class TestModernKanji(unittest.TestCase):
    def test_letters_are_written_as_in_japan_today(self):
        self.assertEqual(modern("出擊、弹数、必要経験值を 100% ABC"), "出撃、弾数、必要経験値を 100% ABC")

    def test_modern_japanese_stays_as_it_is(self):
        for text in ("据え置きの燈台に机と台がある", "国体は同じ、雲の下で叶う", "芸術と医学を学ぶ", "拠点を守る"):
            self.assertEqual(modern(text), text)

    def test_every_letter_has_one_answer_that_is_not_changed_again(self):
        pairs = OLDER + CHINESE
        old, new = pairs[::2], pairs[1::2]
        self.assertEqual(len(old), len(set(old)))
        self.assertFalse(set(old) & set(new))
        new.encode("shift_jis")  # all of them exist in Japanese

    def test_only_on_a_japanese_screen(self):
        self.assertTrue(are_japanese(["出撃", "武器を強化する", "弾数"]))
        self.assertFalse(are_japanese(["出击", "强化武器", "弹药"]))
        self.assertFalse(are_japanese(["무기 강화", "출격"]))
        self.assertFalse(are_japanese(["出撃する"], "zh"))
        self.assertTrue(are_japanese(["出擊"], "ja"))
        self.assertFalse(are_japanese([]))


if __name__ == "__main__":
    unittest.main()
