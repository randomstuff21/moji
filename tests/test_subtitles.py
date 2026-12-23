"""A region drawn around subtitles: lines are translated at once, grow word by word, and never leave a gap.
Uses the pretend screen, OCR and translator of test_overlay_follows."""
import tests  # first: a temporary settings folder, and hands off the mouse

import threading
import time
import unittest
from types import SimpleNamespace as N
from unittest import mock

from meikipop.config.config import config
from meikipop.translate import engines, worker as worker_module
from tests import test_overlay_follows as follows
from tests.test_overlay_follows import H, SIZE, noise

FIRST, SECOND = "設定を変更する", "地図を広げてみ"


class SubtitleCase(follows.FollowCase):
    video = True

    def setUp(self):
        super().setUp()
        for target, name, value in ((config, "translate_area", "region"), (worker_module, "screen_height", lambda _: 3 * H),
                                    (config, "translate_engine", engines.Offline.NAME)):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.worker.ocr_processor.ocr_backend.runs_locally = True
        self.screen.texts = []
        self.count = 0

    def say(self, *texts):
        self.screen.texts = [(t, 100, 300 + i * int(1.4 * SIZE)) for i, t in enumerate(texts)]

    def watch(self, looks, every=0.05):
        """What is shown at each look, while a video plays behind the text."""
        seen = []
        for _ in range(looks):
            self.count += 1
            if self.video:
                self.screen.behind = noise(self.count)
            self.look(every=every)
            seen.append([b.original for b in self.shown])
        return seen


class TestQuick(SubtitleCase):
    def test_a_line_after_a_pause_and_one_right_after_another(self):
        self.watch(20)
        self.say(FIRST)
        self.assertEqual(self.watch(5)[-1], [FIRST])  # 0.25 seconds
        self.watch(20)
        self.say(SECOND)
        seen = self.watch(8)
        self.assertEqual(seen[-1], [SECOND])
        self.assertTrue(all(len(s) == 1 for s in seen), seen)  # the old line stays until then, and never both
        self.assertEqual(self.asked, [FIRST, SECOND])

    def test_the_same_words_again(self):
        self.say(FIRST)
        self.watch(20)
        self.say()
        self.watch(6)
        self.assertEqual(self.shown, [])
        self.say(FIRST)
        self.assertEqual(self.watch(6)[-1], [FIRST])

    def test_a_line_that_is_a_part_of_the_last_one(self):
        self.say(FIRST)
        self.watch(20)
        self.say()
        self.watch(6)
        self.say(FIRST[:4])
        self.assertEqual(self.watch(6)[-1], [FIRST[:4]])

    def test_a_line_with_smaller_characters_than_the_last_one(self):
        self.say(FIRST)
        self.watch(20)
        self.say()
        self.watch(6)
        for b in self.worker.hidden:
            b.size *= 1.5
        self.say(SECOND)
        self.assertEqual(self.watch(6)[-1], [SECOND])

    def test_only_small_regions_and_local_ocr(self):
        self.watch(1)
        self.assertTrue(self.worker.subtitles)
        self.worker.ocr_processor.ocr_backend.runs_locally = False
        self.assertFalse(self.worker.subtitles)
        self.worker.ocr_processor.ocr_backend.runs_locally = True
        for name, value in (("screen_height", lambda _: 2 * H), ("screen_height", lambda _: 0)):
            with mock.patch.object(worker_module, name, value):
                self.worker.reset()
                self.watch(1)
                self.assertFalse(self.worker.subtitles)

    def test_a_still_picture_is_not_read_over_and_over(self):
        self.video = False
        self.say(FIRST)
        self.watch(40)
        reads = self.reads
        self.assertLess(reads, 6)
        self.watch(40)
        self.assertEqual(self.reads, reads)

    def test_the_newest_line_does_not_wait_for_the_one_before(self):
        go_on = threading.Event()
        self.addCleanup(go_on.set)

        def slow(texts):
            if FIRST in texts:
                go_on.wait(10)
            return [f"T {t}" for t in texts]
        self.worker._translate = slow
        self.worker.pools = [worker_module.ThreadPoolExecutor(n) for n in (1, 3)]
        self.worker._sct = N(grab=lambda area: self.screen.shot(), close=lambda: None)

        def wait_for(done):
            end = time.monotonic() + 8
            while not done() and time.monotonic() < end:
                self.watch(1)
                time.sleep(0.005)
            self.assertTrue(done())
        self.say(FIRST)
        wait_for(lambda: self.worker.translating)
        self.say(SECOND)
        wait_for(lambda: [b.original for b in self.shown] == [SECOND])
        go_on.set()
        wait_for(lambda: not self.worker.translating)
        self.assertEqual(self.watch(3)[-1], [SECOND])  # the late answer for the old line isn't shown
        for pool in self.worker.pools:
            pool.shutdown()


class TestCorrections(SubtitleCase):
    def test_a_line_that_was_misread_while_fading_in_is_corrected_once(self):
        self.say(FIRST)
        self.screen.misread = {FIRST: "設走を変乞する"}
        self.watch(2)
        self.assertEqual([b.original for b in self.shown], ["設走を変乞する"])
        self.screen.misread = {}
        seen = [s for s in self.watch(12)]
        self.assertTrue(all(len(s) == 1 for s in seen), seen)
        self.assertEqual(seen[-1], [FIRST])
        self.assertEqual(sum(a != b for a, b in zip(seen, seen[1:])), 1)

    def test_later_mistakes_change_nothing(self):
        self.say(FIRST)
        self.watch(12)
        self.asked.clear()
        self.screen.misread = {FIRST: "設走を変乞する"}
        self.assertEqual(self.watch(60), [[FIRST]] * 60)
        self.assertEqual(self.asked, [])


    def test_rows_that_are_read_in_another_order(self):
        self.say(FIRST)
        self.watch(12)
        self.asked.clear()
        self.screen.misread = {FIRST: FIRST[4:] + FIRST[:4]}
        for ink in (0, 200):  # also when the letters look different, so that it has to be read again
            self.screen.ink = (250, 250, ink)
            self.assertEqual(self.watch(12), [[FIRST]] * 12)
        self.assertEqual(self.asked, [])


class TestGrowing(SubtitleCase):
    LINE = "昨日の夜は雨が降っていたので家で本を読んでいました"

    def grow(self, step, every):
        seen = []
        for n in range(step, len(self.LINE) + step, step):
            self.say(self.LINE[:n])
            seen += self.watch(every)
        return seen

    def test_word_by_word(self):
        for self.video in (True, False):
            with self.subTest(video=self.video):
                self.screen.behind = None
                self.say()
                self.worker.reset()
                self.shown = []
                self.watch(2)
                self.asked.clear()
                seen = self.grow(3, 5)  # three characters every 0.25 seconds
                started = next(i for i, s in enumerate(seen) if s)
                self.assertLess(started, 14)
                self.assertTrue(all(len(s) == 1 for s in seen[started:]), seen)
                seen += self.watch(18)
                self.assertEqual(seen[-1], [self.LINE])
                self.assertLess(len(self.asked), 7)  # not at every word
                lengths = [len(s[0]) for s in seen[started:]]
                self.assertEqual(lengths, sorted(lengths))

    def test_online_translators_only_get_the_whole_line(self):
        with mock.patch.object(config, "translate_engine", engines.MicrosoftFree.NAME):
            self.grow(3, 3)
            self.watch(12)
        self.assertEqual(self.asked[-1], self.LINE)
        self.assertLess(len(self.asked), 3)

    def test_the_first_words_are_not_an_earlier_line(self):
        self.grow(3, 5)
        self.watch(18)
        self.assertEqual([o for o, _ in self.worker.recent], [self.LINE])

    def test_captions_that_roll_up_leave_no_gap(self):
        self.video = False
        self.say(FIRST)
        self.watch(20)
        self.say(FIRST, SECOND[:3])
        self.watch(4)
        self.say(SECOND, "冒険")
        seen = self.watch(12)
        self.assertTrue(all(seen), seen)
        self.assertEqual(len(set("".join(seen[-1]))), len("".join(seen[-1])))  # nothing twice
        self.assertIn(SECOND, "".join(seen[-1]))


if __name__ == "__main__":
    unittest.main()
