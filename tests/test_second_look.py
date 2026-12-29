"""A doubtful text is read once more in a small part of the picture, and floating labels stay put when a game stutters."""
import tests  # first: a temporary settings folder, and hands off the mouse

import unittest
from unittest import mock
from types import SimpleNamespace as N

from PIL import Image

from meikipop.ocr.interface import BoundingBox, Paragraph, Word
from meikipop.translate import look as looks, second_look
from meikipop.translate.worker import _looks_alike
from tests import test_overlay_follows as follows


class TestNumbers(unittest.TestCase):
    def look(self, *readings):
        """Pretends that these texts are read, one at each look. Notes how often somebody looked."""
        self.looks, left = 0, list(readings)

        def look(margin):
            self.looks += 1
            return [left.pop(0)]
        return look

    def test_a_countdown_goes_on_without_a_second_look(self):
        for old, new in (("残り89秒", "残り88秒"), ("残り80秒", "残り79秒"), ("9 / 12", "10 / 12"), ("残り８９秒", "残り88秒")):
            self.assertFalse(second_look.is_a_jump(old, new), (old, new))

    def test_only_another_number_in_the_same_text_is_a_jump(self):
        self.assertTrue(second_look.is_a_jump("残り89秒", "残り38秒"))
        self.assertTrue(second_look.is_a_jump("残り89秒", "残り8秒"))
        self.assertFalse(second_look.is_a_jump("残り89秒", "残り89秒"))
        self.assertFalse(second_look.is_a_jump("残り89秒", "あと38分"))

    def test_a_misread_number_is_corrected(self):
        self.assertEqual(second_look.number_of("残り89秒", "残り38秒", self.look("残り88秒")), "残り88秒")
        self.assertEqual(second_look.number_of("残り89秒", "残り38秒", self.look("残り89秒")), "残り89秒")
        self.assertEqual(second_look.number_of("所持金 500", "所持金 180", self.look("所持金 150", "所持金 150")), "所持金 150")

    def test_a_real_jump_is_believed_after_one_look(self):
        self.assertEqual(second_look.number_of("所持金 500", "所持金 150", self.look("所持金 150", "")), "所持金 150")
        self.assertEqual(self.looks, 1)

    def test_nobody_can_tell(self):
        self.assertIsNone(second_look.number_of("所持金 500", "所持金 180", self.look("所持金 150", "所持金 130")))
        self.assertIsNone(second_look.number_of("所持金 500", "所持金 180", self.look("", "")))


class TestPlaces(unittest.TestCase):
    def test_what_is_read_in_a_part_gets_its_place_in_the_whole(self):
        img = Image.new("RGB", (1000, 500))
        part, rect = second_look.cut_out(img, [(400, 200, 500, 240)], 1.0)
        self.assertEqual(part.size, (rect[2] - rect[0], rect[3] - rect[1]))
        self.assertTrue(rect[0] < 400 and rect[1] < 200 and rect[2] > 500 and rect[3] > 240)
        w, h = part.size
        box = BoundingBox((450 - rect[0]) / w, (220 - rect[1]) / h, 100 / w, 40 / h)
        p = second_look.on_the_whole(Paragraph("図鑑", [Word("図鑑", "", box)], box, False), rect, img.size)
        for b in (p.box, p.words[0].box):
            for value, wanted in zip((b.center_x, b.center_y, b.width, b.height), (0.45, 0.44, 0.1, 0.08)):
                self.assertAlmostEqual(value, wanted, places=6)

    def test_the_part_never_leaves_the_picture(self):
        part, rect = second_look.cut_out(Image.new("RGB", (100, 60)), [(0, 0, 100, 60)], 1.4)
        self.assertEqual((part.size, rect), ((100, 60), (0, 0, 100, 60)))


class TestForeign(unittest.TestCase):
    def test_a_korean_letter_in_a_japanese_menu_is_doubtful(self):
        page = ["開始", "続きから", "仲間", "装備", "道具", "魔法", "設定", "수"]
        self.assertTrue(second_look.is_foreign("수", page))
        self.assertFalse(second_look.is_foreign("装備", page))

    def test_real_korean_is_left_alone(self):
        self.assertFalse(second_look.is_foreign("수", ["시작", "수", "설정", "장비", "동료", "마법", "지도", "도감"]))
        self.assertFalse(second_look.is_foreign("설정", ["開始", "설정"]))


def read(text, *certain):
    box = BoundingBox(0.5, 0.5, 0.1, 0.1)
    return Paragraph(text, [Word(c, "", box, sure) for c, sure in zip(text, certain or [1.0] * len(text))], box, False)


class TestDoubtful(unittest.TestCase):
    PAGE = ["開始", "続きから", "仲間", "装備", "道具", "魔法", "設定", "地図"]

    def better(self, first, *looks):
        left = list(looks)
        best = second_look.better(first, lambda margin: left.pop(0), self.PAGE)
        return best and best.full_text, len(looks) - len(left)

    def test_what_is_doubtful(self):
        self.assertFalse(second_look.is_doubtful(read("図鑑"), self.PAGE))
        for p in (read("図鑑", 0.77, 1.0), read("鑑"), read("수")):
            self.assertTrue(second_look.is_doubtful(p, self.PAGE), p.full_text)

    def test_the_same_reading_again_is_believed_at_once(self):
        self.assertEqual(self.better(read("図鑑", 0.1, 0.97), [read("図鑑")]), ("図鑑", 1))
        self.assertEqual(self.better(read("수"), [read("図鑑")], [read("図鑑")]), ("図鑑", 2))

    def test_half_a_word_is_never_taken_for_the_whole_word(self):
        self.assertEqual(self.better(read("鑑"), [read("図鑑")], [read("図鑑")]), ("図鑑", 2))
        self.assertEqual(self.better(read("鑑"), [read("鑑")], [read("図鑑")]), (None, 2))
        self.assertEqual(self.better(read("鑑"), [read("図鑑")], [read("鑑")]), (None, 2))

    def test_a_drawing_that_looks_like_a_letter_gets_no_help(self):
        self.assertEqual(self.better(read("目", 0.9), [read("目", 0.99)], [read("目", 0.99)]), (None, 2))

    def test_the_same_mistake_twice_is_not_believed(self):
        wrong = read("写をス", 0.9, 1.0, 0.6)
        self.assertEqual(self.better(wrong, [wrong], [wrong]), (None, 2))

    def test_different_readings_decide_nothing(self):
        self.assertEqual(self.better(read("図鑑", 0.8, 1.0), [read("回鑑", 0.5, 1.0)], []), (None, 2))


OFF = 6  # pixels, more than watch.STEP


class TestStutter(follows.FollowCase):
    def places(self):
        return {b.original: b.spot.rect for b in self.shown}

    def float_for(self, looks):
        """The labels float up and down over a moving picture."""
        texts = self.screen.texts
        for i in range(looks):
            self.screen.texts = [(t, x, y + (0, OFF)[i % 2]) for t, x, y in texts]
            self.screen.behind = follows.noise(i)
            self.look()

    def test_floating_labels_stay_put_when_the_game_stands_still_for_a_moment(self):
        self.start()
        self.float_for(20)
        self.assertEqual(self.texts(), {"設定を変更する", "装備を強化する"})
        before = self.places()
        self.look(8)  # 0.8 seconds without a new picture, a few pixels from where the labels were read
        self.assertEqual(self.places(), before)

    def test_a_label_that_moved_once_takes_its_translation_along(self):
        self.start()
        before = self.places()
        self.screen.texts = [(t, x, y + OFF) for t, x, y in self.screen.texts]
        self.look(8)
        for text, (x, y, *_) in self.places().items():
            self.assertEqual((x, y), (before[text][0], before[text][1] + OFF))


class TestHighlight(unittest.TestCase):
    def test_a_label_that_was_read_under_a_highlight_does_not_look_like_its_page(self):
        def label(color, patch):
            return N(look=N(color=color, patch=patch))
        page = [label((255, 255, 255), 1) for _ in range(8)]
        self.assertTrue(_looks_alike(label((225, 230, 231), 1), page))
        self.assertFalse(_looks_alike(label((0, 0, 0), None), page))
        self.assertFalse(_looks_alike(label((255, 255, 255), None), page))
        self.assertTrue(_looks_alike(N(look=None), page))


class TestColors(unittest.TestCase):
    def look(self, color, background, patch=None):
        box = (10, 10, 90, 40)
        return looks.Look([box], 30, color, background, patch=patch)

    def test_a_label_under_a_highlight_gets_the_color_of_its_page(self):
        page = [self.look((255, 255, 255), (30, 40, 60), 1) for _ in range(9)]
        lit = looks.like_the_page(page + [self.look((0, 0, 0), (70, 130, 230))])[-1]
        self.assertEqual((lit.color, lit.own_color), ((255, 255, 255),) * 2)

    def test_dark_letters_on_a_bright_button_stay_dark(self):
        page = [self.look((255, 255, 255), (30, 40, 60), 1) for _ in range(9)]
        self.assertEqual(looks.like_the_page(page + [self.look((0, 0, 0), (250, 240, 200))])[-1].color, (0, 0, 0))


class TestSparks(follows.FollowCase):
    def test_a_spark_that_was_read_as_a_dot_does_not_cost_the_label_its_translation(self):
        self.screen.texts, self.screen.misread = [("鎧を外す", 100, 100), ("装備を強化する", 100, 200)], {"鎧を外す": "鎧を外す・"}
        self.screen.front = [((182, 108, 188, 114), follows.WHITE)]
        while not self.reads:
            self.look()
        self.screen.front, self.screen.misread = [], {}
        self.look(6)
        self.assertEqual(self.texts(), {"鎧を外す", "装備を強化する"})
        for _ in range(10):
            self.look()
            self.assertIn("鎧を外す", self.texts())


class TestClosedPage(follows.FollowCase):
    def test_a_page_that_closed_while_it_was_read_is_not_measured_again(self):
        self.screen = follows.Screen(*[(t, 100 + 400 * (i % 2), 60 + 60 * (i // 2)) for i, t in enumerate(
            ("装備を強化する", "素材を売却する", "武器を選ぶ", "防具を作る", "地図を開く", "依頼を受ける", "宿屋に泊まる", "馬を預ける"))])
        self.start()
        frame = self.worker.frame
        paragraphs = [b.paragraph for b in self.worker.blocks]
        frame.known = [(b.original, b.lines) for b in self.worker.blocks]
        found = [self.worker._block(p, frame) for p in paragraphs]
        self.screen.texts = []
        self.look(1)
        self.assertFalse(self.texts())
        frame.taken_at = self.now - 0.3
        with mock.patch.object(self.worker, "_block") as block:
            self.worker._merge(found, frame, self.worker.moves)
        block.assert_not_called()


class TestReadTwice(follows.FollowCase):
    """The second reading of a new page, while the first one is still being measured."""

    def twice(self, wait=0.4, **now):
        self.screen = follows.Screen(("装備を強化する", 100, 100), ("素材を売却する", 100, 200), ("残り80秒", 100, 300))
        self.start()
        first = self.worker.frame
        paragraphs = [b.paragraph for b in self.worker.blocks]
        self.now += wait
        for name, value in now.items():
            setattr(self.screen, name, value)
        with mock.patch.object(self.worker, "_translate_if_needed"):
            self.look(1)
        first.taken_at = self.worker.frame.taken_at - wait
        first.area = self.worker.frame.area
        return {p.full_text for p in self.worker._read_twice(paragraphs, first, self.worker.ocr_processor.ocr_backend)}

    def test_only_what_reads_the_same_in_the_same_place_is_certain(self):
        self.assertEqual(self.twice(), {"装備を強化する", "素材を売却する", "残り80秒"})
        self.assertEqual(self.twice(misread={"残り80秒": "残り30秒"}), {"装備を強化する", "素材を売却する"})
        self.assertEqual(self.twice(texts=[("装備を強化する", 100, 100), ("素材を売却する", 400, 400)]), {"装備を強化する"})

    def test_the_same_moment_is_no_second_opinion(self):
        self.assertEqual(self.twice(wait=0.05), set())


class TestCountdown(follows.FollowCase):
    """The whole path, with a local OCR engine that misreads the big picture but not the small part."""

    def setUp(self):
        super().setUp()
        self.worker.ocr_processor.ocr_backend.runs_locally = True
        self.screen = follows.Screen(("残り89秒", 100, 100), ("装備を強化する", 100, 200))
        self.small, self.seen = "", []

    def scan(self, image):
        if image.size == (follows.W, follows.H):
            return super().scan(image)
        self.reads += 1
        box = BoundingBox(0.5, 0.5, 0.4, 0.4)
        return [Paragraph(self.small, [Word(c, "", box) for c in self.small], box, False)] if self.small else []

    def show(self, area, blocks):
        super().show(area, blocks)
        self.seen += [b.translated for b in blocks if "残" in b.original]

    def test_a_misread_number_is_never_shown(self):
        self.start()
        self.screen.texts[0] = ("残り88秒", 100, 100)
        self.screen.misread, self.small = {"残り88秒": "残り38秒"}, "残り88秒"
        self.look(8)
        self.assertFalse([t for t in self.seen if "38" in t], self.seen)
        self.assertIn("88", self.seen[-1])

    def test_a_real_jump_is_shown_and_an_unreadable_one_does_not_stay_old_forever(self):
        for small in ("残り30秒", ""):
            with self.subTest(small=small):
                self.worker.reset()
                self.screen.texts[0] = ("残り89秒", 100, 100)
                self.look(8)
                self.screen.texts[0], self.small = ("残り30秒", 100, 100), small
                self.look(8)
                self.assertIn("30", self.seen[-1])


if __name__ == "__main__":
    unittest.main()
