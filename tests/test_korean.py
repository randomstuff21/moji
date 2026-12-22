"""Korean text on screen reaches translate mode, with its spaces. Japanese and Chinese stay without them."""
import unittest
from types import SimpleNamespace as N

from meikipop.ocr.interface import BoundingBox, Paragraph, Word
from meikipop.ocr.providers.postprocessing import group_lines_into_paragraphs
from meikipop.ocr.providers.screenai.provider import ScreenAiOcr


def ocr_line(*words, y=10):
    def box(x, w):
        return N(x=x, y=y, width=w, height=20)
    n, out = 0, []
    for word in words:
        out.append(N(utf8_string=word, symbols=[N(utf8_string=c, bounding_box=box(20 * (n + i), 20))
                                                for i, c in enumerate(word)]))
        n += len(word)
    return N(words=out, bounding_box=box(0, 20 * n), direction=1)


class TestKorean(unittest.TestCase):
    def read(self, *lines):
        found = ScreenAiOcr._transform(None, N(lines=lines), 1000, 1000)
        for p in found:  # HitScanner counts letters in the words to find the place in the text
            self.assertEqual("".join(w.text for w in p.words), p.full_text)
        return [p.full_text for p in found]

    def test_korean_is_kept_with_spaces(self):
        self.assertEqual(self.read(ocr_line("재료가", "부족합니다.")), ["재료가 부족합니다."])

    def test_wrapped_korean_lines_get_a_space(self):
        self.assertEqual(self.read(ocr_line("다행이다.", y=10), ocr_line("걱정했잖아.", y=40)), ["다행이다. 걱정했잖아."])

    def test_japanese_and_chinese_get_no_spaces(self):
        self.assertEqual(self.read(ocr_line("昨日", "は"), ocr_line("ごめん", y=40)), ["昨日はごめん"])
        self.assertEqual(self.read(ocr_line("体力", "不足")), ["体力不足"])

    def test_other_text_is_still_skipped(self):
        self.assertEqual(self.read(ocr_line("Settings", "10:02")), [])

    def test_grouping_leaves_the_given_words_alone(self):
        word = Word("가", "", BoundingBox(0.1, 0.1, 0.1, 0.02))
        lines = [Paragraph("가", [word], BoundingBox(0.1, y, 0.1, 0.02), False) for y in (0.1, 0.12)]
        self.assertEqual(group_lines_into_paragraphs(lines)[0].full_text, "가 가")
        self.assertEqual(word.text, "가")


if __name__ == "__main__":
    unittest.main()
