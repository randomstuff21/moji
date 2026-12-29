"""Two buttons that stand close beside each other are two texts, even if the OCR reads them as one line. The positions are those of
the pause menu of SuperTuxKart, 1440 x 810, where one translation covered both buttons."""
import tests  # first: a temporary settings folder, and hands off the mouse

import unittest
from unittest import mock

from meikipop.config.config import config
from meikipop.ocr.interface import BoundingBox, Paragraph, Word
from meikipop.ocr.providers.postprocessing import group_lines_into_paragraphs, separate_labels

W, H = 1440, 810


def line(text, letters, y, height=23, block=None):
    """`letters`: (left, right) of each one in pixels."""
    words = [Word(c, "", BoundingBox((a + b) / 2 / W, (y + height / 2) / H, (b - a) / W, height / H)) for c, (a, b) in zip(text, letters)]
    x0, x1 = letters[0][0], letters[-1][1]
    return Paragraph(text, words, BoundingBox((x0 + x1) / 2 / W, (y + height / 2) / H, (x1 - x0) / W, height / H), False, block)


def typed(text, x, y, step=25, height=23, **more):
    """Letters of one size. A space is as wide as a letter, as in Japanese."""
    at = [(x + i * step, x + i * step + step - 3) for i, c in enumerate(text) if c != "　"]
    return line(text.replace("　", ""), at, y, height, **more)


JOINED = line("新しいレースを設レースをやり直す", [(397, 422), (427, 445), (451, 469), (474, 496), (502, 516), (525, 547), (548, 570), (575, 597),
                                       (623, 641), (647, 665), (670, 692), (697, 715), (720, 742), (748, 762), (771, 793), (795, 817)], 572)
QUIT = [typed("レースを", 231, 570), typed("やめる", 240, 603)]
REST = typed("定", 486, 602)
OTHERS = [typed("設定", 915, 572), typed("ヘルプ", 1125, 569)]


class Case(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.object(config, "translate_enabled", True)
        patch.start()
        self.addCleanup(patch.stop)

    def read(self, *lines):
        return {p.full_text for p in group_lines_into_paragraphs(separate_labels(list(lines)))}


class TestTwoButtons(Case):
    def test_the_pause_menu(self):
        self.assertEqual(self.read(*QUIT, JOINED, REST, *OTHERS),
                         {"レースをやめる", "新しいレースを設定", "レースをやり直す", "設定", "ヘルプ"})

    def test_the_line_below_one_of_them_is_enough(self):
        self.assertEqual(self.read(JOINED, REST), {"新しいレースを設定", "レースをやり直す"})

    def test_other_labels_in_the_row_are_enough(self):
        self.assertEqual(self.read(JOINED, *OTHERS), {"新しいレースを設", "レースをやり直す", "設定", "ヘルプ"})

    def test_in_other_languages(self):
        self.assertEqual(self.read(typed("单人游戏　多人游戏", 100, 300), typed("选项", 500, 300), typed("帮助", 700, 300)),
                         {"单人游戏", "多人游戏", "选项", "帮助"})
        self.assertEqual(self.read(typed("설정변경　도움말", 100, 300), typed("온라인", 500, 300), typed("종료", 700, 300)),
                         {"설정변경", "도움말", "온라인", "종료"})

    def test_the_letters_still_add_up(self):
        for p in separate_labels([JOINED, REST, *OTHERS]):
            self.assertEqual("".join(w.text for w in p.words), p.full_text)


class TestOneText(Case):
    def test_a_sentence_with_a_space_in_it(self):
        text = "ジッパー　使うとカートが急加速します。制御が難しくなるのでご注意くだ"
        others = [typed("ケーキ　ライバルのカートに投げつけると爆発します。相手の近くにいる時や", 520, 240 + 70 * i) for i in range(4)]
        self.assertIn(text.replace("　", ""), self.read(typed(text, 520, 170), *others))
        self.assertIn(text.replace("　", ""), self.read(typed(text, 520, 170), typed("図鑑", 200, 170), typed("設定", 300, 170)))

    def test_a_sentence_that_goes_on_below(self):
        first, second = typed("ようこそ　勇者よ、ここから先は", 200, 100, block=1), typed("とても危険だ。", 200, 135, block=1)
        self.assertEqual(self.read(first, second), {"ようこそ勇者よ、ここから先はとても危険だ。"})

    def test_a_title_alone(self):
        self.assertEqual(self.read(typed("第一章　旅の始まり", 600, 300)), {"第一章旅の始まり"})

    def test_a_letter_of_its_own_beside_the_label(self):
        self.assertEqual(self.read(typed("攻撃力を強化", 200, 100), typed("強", 500, 135)), {"攻撃力を強化", "強"})


if __name__ == "__main__":
    unittest.main()
