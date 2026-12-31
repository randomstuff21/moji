"""A game shows one hint while it moves. A menu opens, and the hint says something else in the same moment. The old translation has
nothing to do with that page, so it must not wait for the new one."""
import tests  # keep this first
import unittest

import numpy as np

from tests.test_overlay_follows import DARK, H, W, FollowCase

HINT, NEXT = "村の井戸は枯れた", "山の竜を倒してくれ"
MENU = [("冒険を続けよう", 100, 60), ("音量を調整する", 400, 60), ("言語を選択せよ", 100, 160), ("地図を広げてみ", 400, 160)]


class TestMenuOverAHint(FollowCase):
    def setUp(self):
        super().setUp()
        picture = np.random.default_rng(4).integers(0, 255, (H // 40 + 1, W // 40 + 60, 3), np.uint8)
        self.scene, self.step = picture.repeat(40, 0).repeat(40, 1), 0
        self.screen.texts = [(HINT, 100, 420)]
        self.go(40)
        self.assertEqual(self.texts(), {HINT})

    def go(self, times=1, menu=False):
        for _ in range(times):
            self.step += 9
            self.screen.behind = self.scene[:H, self.step:self.step + W].copy()
            self.screen.behind[380:480, 60:W - 60] = DARK
            if menu:
                self.screen.behind[:370] = DARK
            self.look()

    def test_the_old_hint_goes_when_the_menu_was_read(self):
        self.worker._translate = lambda texts: [""] * len(texts)  # the new translations take a while
        self.screen.texts = [(NEXT, 100, 420), *MENU]
        self.go(3, menu=True)
        self.assertNotIn(HINT, self.texts())

    def test_one_more_line_is_no_other_page(self):
        self.screen.texts = [(NEXT, 100, 420), MENU[0]]
        for _ in range(8):
            self.go()
            self.assertTrue(self.texts(), "nothing between the two lines")


if __name__ == "__main__":
    unittest.main()
