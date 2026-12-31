"""Another page came up, and the watching thread hangs in the middle of its look, or the translator is busy. The old translations
can't wait for either."""
import tests  # first: a temporary settings folder, and hands off the mouse

import time
from unittest import mock

import numpy as np

from meikipop.translate import offline, watch, worker as worker_module
from meikipop.translate.engines import Offline
from tests.test_overlay_follows import DARK, H, W, FollowCase

OLD = [("設定を変更する", 100, 100), ("装備を強化する", 100, 200), ("地図を広げてみ", 100, 300)]
NEW = [("冒険を続けよう", 300, 120), ("音量を調整する", 300, 220), ("言語を選択せよ", 300, 320)]


class TestStuck(FollowCase):
    def setUp(self):
        super().setUp()
        self.screen.texts = list(OLD)
        self.start()

    def look_out(self, stuck_for):
        self.worker._capture = object()
        self.screen.texts = list(NEW)
        frame = worker_module.Frame(self.screen.shot(), self.now, (), dict(self.worker.area))
        self.worker.frame = frame  # it has this picture, but nothing is decided yet
        self.worker.began_at = time.perf_counter() - stuck_for
        try:
            with mock.patch.object(self.worker, "_capture_window", lambda area: worker_module.Frame(frame.shot, self.now, (), area)):
                self.worker._take_off(self.worker.on_screen)
        finally:
            self.worker._capture, self.worker.began_at = None, 0.0

    def test_the_lookout_steps_in(self):
        self.look_out(2 * worker_module.STUCK)
        self.assertEqual(self.texts(), set())

    def test_but_not_when_all_goes_well(self):
        self.look_out(0)
        self.assertEqual(self.texts(), {t for t, _, _ in OLD})

    def test_the_old_page_is_gone_before_the_translator_is_told(self):
        shown = []
        self.worker.ahead = [OLD[0][0]]
        self.screen.texts = list(NEW)
        with mock.patch.object(self.worker, "effective_engine", lambda *a: Offline.NAME), \
                mock.patch.object(offline.offline_translator, "drop", lambda *a: shown.append(self.texts())), \
                mock.patch.object(self.worker, "_read_if_needed", lambda *a: None), \
                mock.patch.object(self.worker, "_translate_if_needed", lambda *a: None):
            self.look()
        self.assertEqual(shown, [set()])


class TestLoading(FollowCase):
    def test_a_single_text_goes_with_its_page_even_after_several_pages(self):
        """The rest of the picture changes a moment after the text. Three pages came before, which is not what a game that moves does."""
        rng = np.random.default_rng(1)
        pages = [np.repeat(np.repeat(rng.integers(0, 255, (H // 40 + 1, W // 40 + 1, 3), np.uint8), 40, 0), 40, 1)[:H, :W].copy() for _ in range(5)]
        for page, texts in zip(pages, (OLD, NEW, OLD)):
            self.screen.behind, self.screen.texts = page, list(texts)
            for t, x, y in texts:
                page[y - 10:y + 50, x - 10:x + 330] = DARK
            self.look(6)
        pages[3][90:150, 90:430] = DARK
        self.screen.behind, self.screen.texts = pages[3], [OLD[0]]
        self.look(6)
        self.assertEqual(self.texts(), {OLD[0][0]})
        self.screen.texts = []
        with mock.patch.object(self.worker, "_may_be_text", lambda *a: True):  # the new picture has strokes in it, too
            self.look(1, every=0.04)
            self.screen.behind = pages[4]
            self.look(1, every=0.04)
        self.assertEqual(self.texts(), set())
        self.assertAlmostEqual(self.worker.turned_at, self.now - 0.04)  # it was seen as another page


class TestQuickLook(FollowCase):
    def test_the_old_page_goes_before_it_is_compared_exactly(self):
        self.screen.texts = list(OLD)
        self.start()
        self.screen.texts = list(NEW)
        seen = []
        compare = watch.Watched.compare
        with mock.patch.object(watch.Watched, "compare", lambda *a: seen.append(self.texts()) or compare(*a)):
            self.look()
        self.assertEqual(seen[0], set())

    def test_a_highlighted_text_is_not_gone(self):
        self.screen.texts = list(OLD)
        self.start()
        self.screen.color = (150, 90, 20)
        for b in self.worker.blocks:
            self.assertFalse(b.watched.is_clearly_gone(worker_module.Frame(self.screen.shot(), self.now).pixels))


class TestHighlight(FollowCase):
    def test_a_label_that_stays_gets_its_new_shade_with_the_next_page(self):
        tab = ("設定を変更する", 60, 60)
        self.screen.behind = np.full((H, W, 3), DARK, np.uint8)
        self.screen.behind[40:110, 30:330] = (250, 160, 50)  # its button
        self.screen.texts = [tab, *((t, x + 300, y + 60) for t, x, y in OLD)]
        self.start()
        self.screen.texts = [tab, *((t, x + 150, y + 90) for t, x, y in NEW)]
        self.screen.behind[40:110, 30:330] = (240, 185, 110)
        seen = []
        with mock.patch.object(self.worker, "_recall", lambda *a: seen.append(self.shown) or []):  # that may take long
            self.look()
        (label,), = seen
        self.assertEqual(label.original, tab[0])
        self.assertLess(max(abs(a - b) for a, b in zip(label.look.background, (240, 185, 110))), 12)


class TestFadingIn(FollowCase):
    def test_colors_are_not_those_of_a_menu_that_is_still_half_transparent(self):
        """A light menu was read while the dark wood behind it could still be seen. Its translations take a moment."""
        light = (200, 203, 205)
        menu = [("設定を変更する", 100, 100), ("装備を強化する", 100, 200), ("地図を広げてみ", 100, 300)]
        grain = np.random.default_rng(4).integers(-6, 7, (H, W, 1))
        self.screen.texts, self.screen.ink = menu, (5, 5, 5)
        self.screen.behind = np.clip(np.array((100, 64, 22)) + grain, 0, 255).astype(np.uint8)
        with mock.patch.object(self.worker, "_translate_if_needed", lambda *a: None):
            self.look(1, every=0.05)
            self.screen.behind = np.clip(np.array(light) + grain, 0, 255).astype(np.uint8)
        self.look(1)
        for _ in range(12):
            self.look(1)
            for b in self.shown:
                self.assertLess(max(abs(a - c) for a, c in zip(b.look.background, light)), 25, b.look.background)
                self.assertLess(max(b.look.color), 60, b.look.color)
        self.assertEqual(self.texts(), {t for t, _, _ in menu})


del FollowCase  # its own tests run in their own file
