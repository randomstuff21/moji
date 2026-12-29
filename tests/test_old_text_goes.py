"""Words whose text is gone go too, soon enough that nobody reads them, and nothing slow comes before that.
Uses the pretend screen, OCR and translator of test_overlay_follows."""
import tests  # first: a temporary settings folder, and hands off the mouse

import unittest
from unittest import mock

import numpy as np

from meikipop.translate import look as looks, watch
from tests.test_overlay_follows import FollowCase, H, SIZE, W

START = "いちについて"
SCENERY = np.random.default_rng(4).integers(0, 130, (H // 40 + 1, W // 40 + 60, 3), np.uint8).repeat(40, 0).repeat(40, 1)


class OverAGame(FollowCase):
    """A large word in front of a picture that moves all the time."""

    def setUp(self):
        super().setUp()
        patch = mock.patch.object(looks, "LARGE", 16)  # the letters of the pretend screen are small
        patch.start()
        self.addCleanup(patch.stop)
        self.step = 0
        self.screen.texts = [(START, 300, 200)]

    def drive(self, times=1, every=0.03):
        for _ in range(times):
            self.step += 7
            self.screen.behind = SCENERY[:H, self.step:self.step + W].copy()
            self.look(every=every)


class TestAWordInFrontOfAGame(OverAGame):
    def test_it_goes_when_its_letters_go_even_if_the_scenery_could_be_text(self):
        self.drive(60)
        self.assertEqual(self.texts(), {START})
        self.screen.texts = []
        with mock.patch.object(watch.Watched, "text_here", lambda *_: True), \
                mock.patch.object(watch.Watched, "compare", lambda *_: watch.GONE), \
                mock.patch.object(self.worker, "_merge", lambda *_: None):  # no reading is done that soon
            self.drive(4)  # 0.12 s
        self.assertEqual(self.texts(), set())

    def test_a_line_of_a_dialogue_waits_for_the_next_one(self):
        self.screen.texts = [("村の井戸は枯れてしまったのだ", 100, 420)]
        self.drive(60)
        with mock.patch.object(watch.Watched, "text_here", lambda *_: True), \
                mock.patch.object(watch.Watched, "compare", lambda *_: watch.GONE):
            self.screen.missed = {"村の井戸は枯れてしまったのだ"}
            self.drive(4)
        self.assertTrue(self.texts())

    def test_the_wrong_color_does_not_keep_it_forever(self):
        """Moji once took the color of a wall for that of the letters, so "Start!" seemed to be there for two seconds."""
        self.drive(60)
        self.screen.texts = []
        with mock.patch.object(watch.Watched, "compare", lambda *_: watch.SAME), \
                mock.patch.object(watch.Watched, "is_at", lambda *_: True):
            self.drive(1)
            reads = self.reads
            while self.reads < reads + 2:
                self.drive(1)
                self.assertEqual(self.texts(), {START}, "one or two missed readings mean nothing")
            self.drive(30)
            self.assertEqual(self.texts(), set())
            for _ in range(20):
                self.drive(1)
                self.assertEqual(self.texts(), set(), "and it doesn't come back")

    def test_it_stays_while_it_is_only_missed_now_and_then(self):
        self.drive(60)
        for _ in range(4):
            for missed in ({START}, set()):
                self.screen.missed = missed
                reads = self.reads
                while self.reads == reads:
                    self.drive(1)
                    self.assertEqual(self.texts(), {START})


class TestThePictureChangesALittleLater(FollowCase):
    def test_a_loading_screen_whose_word_goes_first(self):
        self.screen.texts = [("読み込み中です", 300, 300)]
        self.start()
        self.screen.texts = []
        with mock.patch.object(watch.Watched, "text_here", lambda *_: True):  # what comes next has something in the same color
            page = self.worker.page
            self.look(every=0.04)
            self.assertEqual((self.worker.page, self.texts()), (page, {"読み込み中です"}))  # it may be the next line of a dialogue
            self.screen.behind = SCENERY[:H, :W].copy()
            self.look(every=0.04)
            self.assertEqual((self.worker.page, self.texts()), (page + 1, set()))


class TestNothingSlowComesFirst(FollowCase):
    def test_what_is_gone_is_hidden_before_any_cover_is_measured(self):
        self.start()
        self.screen.texts = self.screen.texts[1:]
        self.screen.color = (70, 60, 90)  # the background of the other one changes, so its cover has to follow
        seen = []
        update = self.worker._update_look
        with mock.patch.object(self.worker, "_update_look", lambda *a: seen.append(self.texts()) or update(*a)):
            self.look()
        self.assertTrue(seen)
        self.assertTrue(all(t == {"装備を強化する"} for t in seen))

    def test_the_watching_thread_leaves_the_measuring_to_others(self):
        self.start()
        worker, frame = self.worker, self.worker.frame
        frame.known, frame.looked_closer, frame.unclear = (), False, []
        new = [p for p in type(self.screen)(("地図を広げてみ", 100, 300)).scan()]
        found = []
        for p in new:
            block = worker._block(p, frame)
            block.watched = block.look = None  # as for a text that was known when the reading started
            block.paragraph = p
            found.append(block)
        with mock.patch.object(worker, "helpers", object()), mock.patch.object(looks, "read_look", side_effect=AssertionError):
            worker._merge(found, frame, worker.moves)
        self.assertEqual(worker.unmeasured, new)
        self.assertNotIn("地図を広げてみ", {b.original for b in worker.blocks})
        self.screen.texts.append(("地図を広げてみ", 100, 300))
        self.look()
        worker._merge(*worker._measure_again(new, worker.frame, worker.moves))
        self.assertIn("地図を広げてみ", {b.original for b in worker.blocks})


if __name__ == "__main__":
    unittest.main()
