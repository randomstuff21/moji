"""The part of the on-screen check that compares what Moji drew with what could be read. No windows are shown."""
import tests  # first: a temporary settings folder, and hands off the mouse

import unittest

import numpy as np

from tests.on_screen.measure import Drawn, Item, Limits, measure, passed, summary

RECT, ELSEWHERE = [10, 10, 110, 30], [10, 60, 110, 80]
HELLO, BYE = "今日はいい天気", "駅前で待っています"


def text(words, rect=RECT, key="a", **more):
    return {"key": key, "text": words, "rect": rect, "slot": "", "growing": False, "plain": True, "covered": False, **more}


def item(words, translated="T", rect=RECT, size=20, color=(0, 0, 0), place=None):
    return Item(words, translated, size, color, tuple(place or rect), tuple(rect))


def picture(shade):
    pixels = np.full((100, 200, 4), shade, np.uint8)
    pixels[..., 3] = 255
    return pixels


class TestMeasure(unittest.TestCase):
    def check(self, truth, drawn, end=10.0):
        problems, appear, vanish = measure(truth, drawn, end)
        self.problems, self.appear, self.vanish = problems, appear, vanish
        return [p.kind for p in problems]

    def test_a_good_translation(self):
        self.assertEqual(self.check([(1, [text(HELLO)]), (5, [])], [Drawn(1.4, [item(HELLO)]), Drawn(5.05)]), [])
        self.assertAlmostEqual(self.appear[0][1], 0.4)
        self.assertAlmostEqual(self.vanish[0][1], 0.05)
        self.assertTrue(passed(summary(self.problems, self.appear, self.vanish, Limits(1, 0.3))))
        self.assertFalse(passed(summary(self.problems, self.appear, self.vanish, Limits(0.3, 0.3))))  # too late
        self.assertFalse(passed(summary(self.problems, self.appear, self.vanish, Limits(1, 0.01))))   # stays too long

    def test_nothing_measured_is_not_a_pass(self):
        self.assertFalse(passed(summary(*measure([], [], 1.0), Limits(1, 1))))

    def test_flicker(self):
        drawn = [Drawn(1.4, [item(HELLO)]), Drawn(3), Drawn(3.04, [item(HELLO)])]
        self.assertEqual(self.check([(1, [text(HELLO)])], drawn), ["flicker"])
        self.assertAlmostEqual(self.problems[0].seconds, 0.04)

    def test_a_translation_that_changes_while_its_text_stays(self):
        for what in (dict(translated="U"), dict(size=21), dict(color=(9, 9, 9)), dict(place=(14, 10, 114, 30))):
            with self.subTest(what):
                drawn = [Drawn(1.4, [item(HELLO)]), Drawn(3, [item(HELLO, **what)])]
                self.assertEqual(self.check([(1, [text(HELLO)])], drawn), ["changed"])

    def test_pixels_that_change(self):
        def drawn(*screens):
            return [Drawn(1.4, [item(HELLO)], picture(0), screens[0]), Drawn(3, [item(HELLO)], picture(90), screens[1])]
        self.assertEqual(self.check([(1, [text(HELLO)])], drawn(picture(5), picture(5))), ["changed"])
        # A cover with the color of a window that is long gone: the background hardly changed
        self.assertEqual(self.check([(1, [text(HELLO)])], drawn(picture(5), picture(9))), ["changed"])
        # The end of a shadow that fades away in steps, which the cover follows a moment later
        steps = [Drawn(3 + i / 20, [item(HELLO)], picture(cover), picture(behind))
                 for i, (cover, behind) in enumerate(((60, 60), (60, 20), (60, 8), (5, 5)))]
        self.assertEqual(self.check([(1, [text(HELLO)])], [Drawn(2.9, [item(HELLO)], picture(60), picture(60)), *steps]), [])
        # A shadow falls on a text that stood still for long. First only something else is drawn, then its cover follows
        drawn_first = [Drawn(1.4, [item(HELLO)], picture(5), picture(5)), Drawn(5, [item(HELLO)], picture(5), picture(60)),
                       Drawn(5.05, [item(HELLO)], picture(60), picture(60))]
        self.assertEqual(self.check([(1, [text(HELLO)])], drawn_first), [])
        # But not when that takes too long
        drawn_first[-1].t = 6
        self.assertEqual(self.check([(1, [text(HELLO)])], drawn_first), ["changed"])
        # The cover takes on a background that changed, such as the shadow of a window
        self.assertEqual(self.check([(1, [text(HELLO)])], drawn(picture(5), picture(50))), [])
        # Over a video it always changes
        self.assertEqual(self.check([(1, [text(HELLO, plain=False)])], drawn(picture(5), picture(5))), [])

    def test_a_picture_with_nothing_on_the_text_is_a_flicker(self):
        drawn = [Drawn(1.4, [item(HELLO)], picture(0)), Drawn(3, [item(HELLO)], np.zeros((100, 200, 4), np.uint8)),
                 Drawn(3.1, [item(HELLO)], picture(0))]
        self.assertEqual(self.check([(1, [text(HELLO)])], drawn), ["flicker"])

    def test_the_old_translation_stays_until_the_new_one_is_ready(self):
        truth = [(1, [text(HELLO, slot="sub")]), (3, [text(BYE, slot="sub")])]
        good = [Drawn(1.4, [item(HELLO)]), Drawn(3.3, [item(BYE, "U")])]
        self.assertEqual(self.check(truth, good), [])
        self.assertAlmostEqual(self.appear[1][1], 0.3)
        self.assertEqual(self.check(truth, [good[0], Drawn(3.1), good[1]]), ["flicker"])

    def test_the_old_translations_do_not_stay_on_a_new_page(self):
        rects = [[10, 10 + 25 * i, 110, 30 + 25 * i] for i in range(3)]
        old, new = (HELLO, "海が青くて広い", "新しい本を読む"), (BYE, "犬が庭で遊ぶ", "電車が遅れています")

        def page(words):
            return [text(w, r, f"label{i}", slot=f"label{i}") for i, (w, r) in enumerate(zip(words, rects))]

        def drawn(t, words):
            return Drawn(t, [item(w, w, r) for w, r in zip(words, rects)])
        truth = [(1, page(old)), (3, page(new))]
        self.assertEqual(self.check(truth, [drawn(1.4, old), Drawn(3.1), drawn(3.5, new)]), [])
        self.assertAlmostEqual(self.appear[-1][1], 0.5)
        self.assertEqual(self.check(truth, [drawn(1.4, old), Drawn(3.2), drawn(3.5, new)]), ["left behind"] * 3)
        self.assertEqual(self.check(truth, [drawn(1.4, old), drawn(3.5, new)]), ["left behind"] * 3)

    def test_two_labels_that_change_are_no_new_page(self):
        rects = [[10, 10, 110, 30], [10, 35, 110, 55]]
        old, new = (HELLO, "海が青くて広い"), (BYE, "犬が庭で遊ぶ")
        truth = [(t, [text(w, r, f"label{i}", slot=f"label{i}") for i, (w, r) in enumerate(zip(words, rects))]) for t, words in ((1, old), (3, new))]

        def drawn(t, words):
            return Drawn(t, [item(w, w, r) for w, r in zip(words, rects)])
        self.assertEqual(self.check(truth, [drawn(1.4, old), Drawn(3.1), drawn(3.5, new)]), ["flicker"] * 2)

    def test_left_behind(self):
        # An old picture that comes up again later, for less than a hundredth of a second
        drawn = [Drawn(1.4, [item(HELLO)]), Drawn(3.05), Drawn(6, [item(HELLO)]), Drawn(6.006)]
        self.assertEqual(self.check([(1, [text(HELLO)]), (3, [])], drawn), ["left behind"])
        # A window comes over the text
        drawn = [Drawn(1.4, [item(HELLO)]), Drawn(4)]
        self.check([(1, [text(HELLO)]), (3, [text(HELLO, covered=True)])], drawn)
        self.assertFalse(passed(summary(self.problems, self.appear, self.vanish, Limits(1, 0.3))))

    def test_missing(self):
        self.assertEqual(self.check([(1, [text(HELLO), text(BYE, ELSEWHERE, "b")])], [Drawn(1.4, [item(HELLO)])]), ["missing"])

    def test_a_number_that_was_not_updated(self):
        truth = [(1, [text("残り時間86秒", slot="t")]), (3, [text("残り時間85秒", slot="t")]), (5, [])]
        self.assertIn("missing", self.check(truth, [Drawn(1.4, [item("残り時間86秒")]), Drawn(5.05)]))

    def test_a_caption_that_grows(self):
        part, whole = "まず野菜を", "まず野菜を細かく切ってください"
        longer = [10, 10, 300, 30]
        truth = [(1, [text(part, slot="c", growing=True)]), (1.5, [text(whole, longer, slot="c")])]
        drawn = [Drawn(1.2, [item(part, "First")], picture(0)), Drawn(1.9, [item(whole, "First, chop", longer)], picture(0))]
        self.assertEqual(self.check(truth, drawn), [])
        self.assertEqual([(round(s, 2), what) for _, s, what in self.appear], [(0.2, "first words"), (0.4, "whole text")])


if __name__ == "__main__":
    unittest.main()
