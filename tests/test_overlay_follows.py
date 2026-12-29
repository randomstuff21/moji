"""Translations stay while their text is on the screen, and disappear at once when it isn't.
The screens are drawn here and the OCR and translator are pretended, so nothing real is read or sent."""
import tests  # first: a temporary settings folder, and hands off the mouse

import threading
import time
import unittest
from dataclasses import replace
from types import SimpleNamespace as N
from unittest import mock

import numpy as np
from PyQt6.QtCore import QRectF
from PyQt6.QtGui import QColor, QImage, QPainter
from PyQt6.QtWidgets import QApplication

from meikipop.config.config import config
from meikipop.gui import blend
from meikipop.gui.translate_overlay import BoxOverlay, InPlaceOverlay
from meikipop.ocr.interface import BoundingBox, Paragraph, Word
from meikipop.translate import engines, look as looks, offline, watch, worker as worker_module
from meikipop.translate.worker import TranslateWorker
from meikipop.utils.open_windows import Window, open_windows

W, H, SIZE = 800, 600, 20
DARK, WHITE = (40, 44, 52), (250, 250, 250)


def letter(char):
    """A made-up shape for each character, always the same one."""
    grid = np.random.default_rng(ord(char)).random((6, 6)) < 0.5
    grid[0, 0] = grid[5, 5] = True
    return np.pad(grid.repeat(3, 0).repeat(3, 1), 1)


class Screen:
    """A pretend screen: texts at positions, with something behind and in front of them."""

    def __init__(self, *texts, color=DARK):
        self.texts, self.color, self.behind, self.front, self.ink = list(texts), color, None, [], WHITE
        self.missed, self.misread = set(), {}

    def picture(self):
        image = np.full((H, W, 3), self.color, np.uint8) if self.behind is None else self.behind.copy()
        for text, x, y in self.texts:
            for i, c in enumerate(text):
                if 0 <= y <= H - SIZE:
                    image[y:y + SIZE, x + i * SIZE:x + (i + 1) * SIZE][letter(c)] = self.ink
        for (x0, y0, x1, y1), color in self.front:
            image[y0:y1, x0:x1] = color
        return image

    def shot(self):
        raw = np.dstack([self.picture()[..., ::-1], np.zeros((H, W), np.uint8)]).tobytes()
        return N(raw=raw, bgra=raw, size=(W, H), width=W, height=H)

    def scan(self, _image=None):
        found = []
        for text, x, y in self.texts:
            hidden = any(x < r[2] and x + len(text) * SIZE > r[0] and y < r[3] and y + SIZE > r[1]
                         for r, _ in self.front)
            if text in self.missed or hidden or not 0 <= y <= H - SIZE:
                continue
            words = [Word(c, "", BoundingBox((x + (i + .5) * SIZE) / W, (y + SIZE / 2) / H, .9 * SIZE / W, .9 * SIZE / H))
                     for i, c in enumerate(self.misread.get(text, text))]
            width = len(words) * SIZE
            found.append(Paragraph("".join(w.text for w in words), words, BoundingBox(
                (x + width / 2) / W, (y + SIZE / 2) / H, width / W, SIZE / H), False))
        return found


def noise(seed):
    small = np.random.default_rng(seed).integers(0, 130, (H // 20, W // 20, 3), np.uint8)
    return small.repeat(20, axis=0).repeat(20, axis=1)


class FollowCase(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        for name, value in (("translate_style", "blend"), ("translate_area", "1"), ("translate_display", "inplace"),
                            ("translate_source_lang", "ja"), ("font_family", ""), ("translate_font_size", 18)):
            patch = mock.patch.object(config, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.screen = Screen(("設定を変更する", 100, 100), ("装備を強化する", 100, 200))
        self.reads = 0
        self.asked = []
        self.worker = TranslateWorker(N(running=False), N(ocr_lock=threading.Lock(), ocr_backend=N(scan=self.scan)))
        self.worker._translate = self.translate
        self.overlay = InPlaceOverlay()
        self.addCleanup(self.overlay.deleteLater)
        self.shown, self.updates = [], 0
        self.worker.signals.result.connect(self.show)
        self.now = 1000.0
        self.windows = [Window(1, (0, 0, W, H), "Page one - Browser")]
        patch = mock.patch.object(worker_module, "open_windows", lambda: tuple(self.windows))
        patch.start()
        self.addCleanup(patch.stop)

    def scan(self, image):
        self.reads += 1
        return self.screen.scan(image)

    def translate(self, texts):
        self.asked += texts
        return [f"T {t}" for t in texts]

    def show(self, area, blocks):
        self.updates += 1
        self.shown = blocks
        self.overlay.show_blocks(area, blocks)

    def look(self, times=1, every=0.1):
        """The worker looks at the screen, and time passes."""
        for _ in range(times):
            with mock.patch.object(worker_module.mss, "mss") as mss, \
                    mock.patch.object(worker_module.time, "perf_counter", lambda: self.now):
                mss.return_value.__enter__.return_value.grab.return_value = self.screen.shot()
                self.worker._tick({"left": 0, "top": 0, "width": W, "height": H})
            self.now += every

    def start(self):
        self.look(6)
        self.assertEqual(self.texts(), {t for t, _, _ in self.screen.texts})
        self.updates = 0
        self.asked.clear()

    def texts(self):
        return {b.original for b in self.shown}


class TestMissedReads(FollowCase):
    def test_translation_stays_when_the_ocr_misses_or_misreads_the_text(self):
        self.start()
        for i, (missed, misread) in enumerate((({"設定を変更する"}, {}), (set(), {"設定を変更する": "殴走乞奕吏"}),
                                               ({"設定を変更する", "装備を強化する"}, {}))):
            self.screen.missed, self.screen.misread = missed, misread
            self.screen.front = [((700, 500, 740, 510 + 10 * i), WHITE)]  # something else makes it read again
            reads = self.reads
            self.look(5)
            self.assertGreater(self.reads, reads)
        self.assertEqual((self.updates, self.asked), (0, []))
        self.assertEqual(self.texts(), {"設定を変更する", "装備を強化する"})

    def test_an_unchanged_screen_is_not_read_again(self):
        self.start()
        reads = self.reads
        self.look(50)
        self.assertEqual((self.reads, self.updates), (reads, 0))


class TestLetters(unittest.TestCase):
    def test_letters_with_an_outline_can_be_seen_in_a_bright_scene(self):
        """White letters may still be there when the picture turns white. With a black outline they would be visible."""
        for outline in (True, False):
            pixels = np.full((60, 200, 3), 90, np.uint8)
            letters = np.zeros((60, 200), bool)
            for x in range(12, 186, 12):
                if outline:
                    pixels[20:40, x - 2:x + 6] = 0
                    letters[20:40, x - 2:x + 6] = True
                pixels[22:38, x:x + 4] = 250
                letters[22:38, x:x + 4] = True
            text = watch.Watched(pixels, [(8, 20, 192, 40)], 20, False, letters, color=(250, 250, 250))
            bright = np.full((60, 200, 3), 245, np.uint8)
            self.assertEqual(text.outlined, outline)
            self.assertEqual(text.color.tolist(), [250] * 3)  # not the gray between white and black
            self.assertEqual(text.can_tell(bright), outline)
            self.assertFalse(text.strokes_here(bright))
        other = watch.Watched(pixels, [(8, 20, 192, 40)], 20, False, letters, color=(0, 0, 0))  # made up by look.py
        self.assertFalse(other.outlined)

    def test_background_that_looked_like_letters_is_left_out(self):
        def picture(behind):
            pixels = np.full((60, 200, 3), 90, np.uint8)
            pixels[20:40, 10:190:10] = 250   # the letters
            pixels[20:40, 11:190:10] = 250
            pixels[20:40, 15:190:20] = behind
            return pixels
        first, second = picture(250), picture(20)
        letters = (first == 250).all(axis=2)
        old = watch.Watched(first, [(10, 20, 190, 40)], 20, False, letters)
        new = watch.Watched(second, [(10, 20, 190, 40)], 20, False, letters)
        new.learn(old)
        x, y = new.rect[:2]
        self.assertFalse(new.letters[30 - y, 15 - x])
        self.assertTrue(new.letters[30 - y, 10 - x])


class TestMoving(FollowCase):
    def test_scrolling_hides_at_once_and_then_follows_without_translating(self):
        self.start()
        before = {b.original: (b.look.box, b.look.color, b.look.size, b.font_px) for b in self.shown}
        for step in (37, 60, 23):
            self.screen.texts = [(t, x, y + step) for t, x, y in self.screen.texts]
            self.look()
            self.assertFalse([b for b in self.shown if abs(b.look.box[1] - dict(
                (t, y) for t, _, y in self.screen.texts)[b.original]) > 5], "a translation is in the wrong place")
        reads = self.reads
        self.look(2)
        self.assertEqual(self.reads, reads)
        self.assertEqual(self.texts(), {"設定を変更する", "装備を強化する"})
        self.assertEqual(self.asked, [])
        for b in self.shown:
            box, *style = before[b.original]
            self.assertLess(abs(b.look.box[1] - box[1] - 120), 3)
            self.assertEqual([b.look.color, b.look.size, b.font_px], style)

    def test_text_that_scrolls_away_and_new_text(self):
        self.start()
        self.screen.texts = [("装備を強化する", 100, 60), ("冒険を続ける", 100, 160)]
        self.look()
        self.assertNotIn("設定を変更する", self.texts())
        self.look(8)
        self.assertEqual(self.texts(), {"装備を強化する", "冒険を続ける"})
        self.assertEqual(self.asked, ["冒険を続ける"])

    def test_dragging_a_window_moves_only_its_text(self):
        self.start()
        self.screen.texts[1] = ("装備を強化する", 333, 417)
        self.look()
        self.assertFalse([b for b in self.shown if b.original == "装備を強化する" and b.look.box[1] < 400])
        self.look(3)
        moved = next(b for b in self.shown if b.original == "装備を強化する")
        self.assertLess(max(abs(moved.look.box[0] - 333), abs(moved.look.box[1] - 417)), 5)
        self.assertEqual(self.asked, [])

    def test_half_covered_text_is_not_read_as_something_else(self):
        self.start()
        h = self.worker.blocks[0]
        part = self.worker._read(self.worker.frame, self.worker.moves)[0][0]
        part.original, part.size = "早会斗", h.size * 0.5
        self.worker.blocks, self.worker.hidden = [], [h]
        h.hidden_since = self.now
        self.worker._merge([part], self.worker.frame, self.worker.moves)
        self.assertEqual(self.worker.blocks, [])

    def test_a_picture_from_after_the_move_can_be_used(self):
        """A chat pushes its messages up. That is only noticed a little later, but the reading was already right."""
        self.start()
        self.screen.texts = [(t, x, y - 40) for t, x, y in self.screen.texts] + [("新しい伝言です", 100, 260)]
        self.look()
        frame = self.worker.frame
        self.worker.in_place_since, moves = frame.taken_at, self.worker.moves
        found = self.worker._read(frame, moves)[0]
        self.worker.moves += 1
        self.worker._merge(found, frame, moves)
        self.assertIn("新しい伝言です", {b.original for b in self.worker.blocks})

    def test_text_that_moved_while_it_was_being_read_is_read_again(self):
        self.start()
        found = self.worker._read(self.worker.frame, self.worker.moves)
        self.worker.moves += 1
        self.worker._merge(*found)
        self.assertIsNone(self.worker.read_frame)


class TestCovered(FollowCase):
    def test_a_window_that_covers_only_the_feet_of_the_letters_keeps_it_hidden(self):
        """Nearly all of every letter is still there, so it must not come back until the window is gone."""
        self.start()
        page, rect = self.windows, (60, 100 + SIZE - 5, 500, 190)
        self.windows, self.screen.front = [Window(7, rect, "Other"), *page], [(rect, (200, 200, 200))]
        self.look()
        self.assertEqual(self.texts(), {"装備を強化する"})
        for _ in range(12):
            self.look()
            self.assertEqual(self.texts(), {"装備を強化する"})
        self.windows, self.screen.front = page, []
        self.look(5)
        self.assertEqual(self.texts(), {"設定を変更する", "装備を強化する"})

    def test_a_window_on_top_hides_the_translation_at_the_next_look(self):
        self.start()
        self.screen.front = [((80, 80, 500, 150), (200, 200, 200))]
        self.look()
        self.assertEqual(self.texts(), {"装備を強化する"})
        self.look(5)
        self.assertEqual(self.texts(), {"装備を強化する"})
        self.screen.front = []
        self.look(2)
        self.assertEqual(self.texts(), {"設定を変更する", "装備を強化する"})
        self.assertEqual(self.asked, [])

    def test_a_window_over_only_a_part_or_in_the_color_of_the_letters(self):
        for cover in ((180, 80, 500, 150), (60, 60, 500, 150)):
            for color in (WHITE, DARK, (90, 90, 90)):
                with self.subTest(cover=cover, color=color):
                    self.screen.front = []
                    self.worker.reset()
                    self.look(6)
                    self.screen.front = [(cover, color)]
                    self.look()
                    self.assertNotIn("設定を変更する", self.texts())

    def test_another_page_removes_everything(self):
        self.start()
        self.screen = Screen(color=(255, 255, 255))
        self.look()
        self.assertEqual(self.shown, [])

    def test_a_menu_next_to_the_text_is_not_covered_by_the_translation(self):
        self.worker._translate = lambda texts: ["A much longer translation than the original text"] * len(texts)
        self.start()
        before = next(b for b in self.shown if b.original == "設定を変更する").spot
        self.assertGreater(before.drawn[2], 300)
        self.screen.front = [((260, 60, 600, 160), (120, 60, 60))]
        self.look(2)
        after = next(b for b in self.shown if b.original == "設定を変更する")
        self.assertEqual(after.spot, before)  # same size and place, as if the menu lies on top of it
        picture = QImage(W, H, QImage.Format.Format_ARGB32_Premultiplied)
        picture.fill(0)
        painter = QPainter(picture)
        self.overlay._clip(painter, after)
        painter.fillRect(0, 0, W, H, QColor("red"))
        painter.end()
        self.assertEqual([picture.pixelColor(x, 110).alpha() for x in (200, 300, 500)], [255, 0, 0])
        self.overlay.show_blocks({"left": 0, "top": 0, "width": W, "height": H}, self.shown)
        picture = self.overlay.grab().toImage()
        drawn = [x for x in range(280, 580) for y in range(80, 140, 2) if picture.pixelColor(x, y) != picture.pixelColor(590, 60)]
        self.assertEqual(drawn, [])
        self.assertLess(max(x0 for x0, _, _, _ in after.clip), 600)
        self.assertLess(abs(min(x0 for x0, _, _, _ in after.clip) - 260), 10)
        self.screen.front = []
        self.look()
        after = next(b for b in self.shown if b.original == "設定を変更する")
        self.assertEqual((after.spot, after.clip), (before, ()))

    def start_long(self):
        """A translation that is much longer than its text, which ends at x = 240."""
        self.worker._translate = lambda texts: ["A much longer translation than the original text"] * len(texts)
        self.start()

    def cut(self):
        return next(b for b in self.shown if b.original == "設定を変更する").clip

    def test_an_opening_window_cuts_the_translation_only_once(self):
        """Windows shows it a little smaller at first, but says at once where it will end."""
        self.start_long()
        spot = next(b for b in self.shown if b.original == "設定を変更する").spot
        final = (300, 60, 760, 400)
        self.windows.insert(0, Window(2, final, "Another window"))
        cuts = []
        for smaller in (22, 16, 9, 4, 0, 0, 0):
            rect = final[0] + smaller, final[1] + smaller, final[2] - smaller, final[3] - smaller
            self.screen.front = [(rect, (120, 60, 60))]
            self.look(every=0.03)
            cuts.append(self.cut())
        self.assertEqual(len(set(cuts)), 1, cuts)
        self.assertEqual({x0 for x0, _, _, _ in cuts[0]}, {300})  # its final edge, so nothing is ever drawn over it
        self.assertEqual(next(b for b in self.shown if b.original == "設定を変更する").spot, spot)

    def test_a_window_that_still_has_the_color_of_the_page(self):
        """Many windows are blank for a moment when they open. Only their edge can be seen then."""
        self.start_long()
        end = next(b for b in self.shown if b.original == "設定を変更する").spot.drawn[2]  # depends on the PC's fonts
        x0, y0, x1, y1 = final = (300, 60, 760, 400)
        self.windows.insert(0, Window(2, final, "Another window"))
        edge = (120, 60, 60)
        self.screen.front = [((x0, y0, x0 + 16, y1), edge), ((x1 - 16, y0, x1, y1), edge),
                             ((x0, y0, x1, y0 + 16), edge), ((x0, y1 - 16, x1, y1), edge)]
        self.look(every=0.03)
        blank = self.cut()
        self.screen.front = [(final, edge)]
        self.look(3, every=0.03)
        self.assertEqual(blank, self.cut())
        self.assertEqual(len(blank), 1)
        self.assertEqual(blank[0][0], 300)
        self.assertEqual(blank[0][2], end)  # up to the end of the translation

    def test_a_see_through_window_cuts_only_where_something_can_be_seen(self):
        self.start_long()
        self.windows.insert(0, Window(2, (250, 0, W, H), "An overlay of another program"))
        self.screen.front = [((400, 60, 600, 160), (120, 60, 60))]
        self.look(3)
        self.assertGreater(min(x0 for x0, _, _, _ in self.cut()), 385)

    def test_the_original_never_shows_beside_a_window_that_opens(self):
        """The window's frame reaches over the last letters, but nothing can be seen there."""
        self.start_long()
        self.windows.insert(0, Window(2, (232, 60, 700, 400), "Another window"))
        self.screen.front = [((250, 60, 700, 400), (120, 60, 60))]
        self.look(3)
        self.assertGreaterEqual(min(x0 for x0, _, _, _ in self.cut()), 240)

    def test_a_shadow_on_the_text_does_not_cut_the_cover(self):
        """The shadow of a window next to the text isn't something in front of it: the original must stay covered."""
        self.start()
        b = next(b for b in self.shown if b.original == "設定を変更する")
        picture = self.screen.picture()
        picture[85:105, 60:400] = (picture[85:105, 60:400] * 0.55).astype(np.uint8)
        self.screen.picture = lambda: picture
        self.look(3)
        after = next(b for b in self.shown if b.original == "設定を変更する")
        self.assertTrue(after.clip)  # the space around it is still left alone
        x0, y0, x1, y1 = looks.union(b.lines)
        for left, top, right, bottom in after.clip:
            self.assertFalse(left < x1 and right > x0 and top < y1 and bottom > y0, (left, top, right, bottom))

    def test_text_that_is_cut_off_by_the_edge_of_a_window(self):
        """Only the lower halves of the letters can be seen, which the OCR reads as something else."""
        self.start()
        self.screen.front = [((60, 60, 500, 110), (200, 200, 200))]
        self.windows.insert(0, Window(2, (60, 60, 500, 110), "Another window"))
        scan = self.screen.scan

        def scan_with_rest(image=None):
            words = [Word(c, "", BoundingBox((100 + (i + .5) * SIZE) / W, 115 / H, .9 * SIZE / W, 9 / H))
                     for i, c in enumerate("心出発夊土")]
            return scan(image) + [Paragraph("心出発夊土", words, BoundingBox(150 / W, 115 / H, 100 / W, 9 / H), False)]
        self.screen.scan = scan_with_rest
        for i in range(50):  # longer than CUT_OFF_FOR
            self.screen.texts[1] = ("装備を強化する", 100, 200 + 20 * (i // 10 % 2))
            self.look()
            self.assertLessEqual(self.texts(), {"装備を強化する"})

    def test_a_line_that_comes_out_from_under_a_window_that_is_dragged(self):
        """The piece that can be read meanwhile would get a translation of its own."""
        self.start()
        for i in range(14):
            edge = 100 + 4 * SIZE + 2 + i  # still over the end of the line
            self.windows[:-1] = [Window(2, (edge, 280, 600, 340), "Another window")]
            if i > 1:  # already moving
                self.screen.texts[2:] = [("町の図書", 100, 300)]
            self.look()
        self.assertNotIn("町の図書", self.asked)
        self.look(6)  # left there, that piece is all there is
        self.assertIn("町の図書", self.texts())

    def test_a_line_of_the_page_with_one_of_a_window_that_fades_out(self):
        """For a moment both can be read, and the OCR takes them for one paragraph."""
        self.start()
        self.screen.front = [((60, 60, 500, 170), (90, 60, 60))]
        self.windows.insert(0, Window(2, (60, 60, 500, 170), "Another window"))
        self.look(6)
        self.assertEqual(self.texts(), {"装備を強化する"})
        self.windows.pop(0)
        scan = self.screen.scan

        def scan_both(image=None):
            words = [Word(c, "", BoundingBox((100 + (i + .5) * SIZE) / W, (y + SIZE / 2) / H, .9 * SIZE / W, .9 * SIZE / H))
                     for text, y in (("設定を変更する", 100), ("窓を閉じる", 130)) for i, c in enumerate(text)]
            return scan(image) + [Paragraph("設定を変更する窓を閉じる", words, BoundingBox(170 / W, 125 / H, 140 / W, 50 / H), False)]
        self.screen.scan = scan_both
        for _ in range(4):  # it fades out
            self.screen.front = [((100, 104, 170, 110), (90, 60, 60)), ((100, 130, 200, 150), (200, 200, 200))]
            self.look(every=0.07)
            self.assertNotIn("設定を変更する窓を閉じる", {b.original for b in self.worker.blocks})
        self.screen.front, self.screen.scan = [], scan
        for _ in range(8):
            self.look()
            self.assertLessEqual(self.texts(), {"設定を変更する", "装備を強化する"})
        self.assertEqual(self.texts(), {"設定を変更する", "装備を強化する"})
        self.assertNotIn("設定を変更する窓を閉じる", self.asked)

    def test_nothing_old_is_left_in_a_hidden_overlay(self):
        """Windows shows the last picture of a window again when it comes back, so that picture must be empty."""
        self.start()
        painted = []

        class Spy(InPlaceOverlay):
            def paintEvent(self, event):
                super().paintEvent(event)
                painted.append(len(self.blocks))
        overlay = Spy()
        self.addCleanup(overlay.deleteLater)
        overlay.show_blocks({"left": 0, "top": 0, "width": W, "height": H}, self.shown)
        self.app.processEvents()
        self.assertEqual(painted[-1], 2)
        overlay.hide()
        self.assertEqual(painted[-1], 0)

    def test_nothing_old_is_left_in_a_hidden_box(self):
        self.start()
        box = BoxOverlay()
        self.addCleanup(box.deleteLater)
        box.show_blocks({"left": 0, "top": 0, "width": W, "height": H}, self.shown)
        self.assertTrue(box.frame.isVisible())
        box.hide()
        self.assertFalse(box.frame.isVisibleTo(box))
        box.show_blocks({"left": 0, "top": 0, "width": W, "height": H}, self.shown)
        self.assertTrue(box.frame.isVisible())
        self.assertIn("T 設定", box.label.text())

    def test_hidden_while_translating(self):
        """Nothing is shown for text that vanished before its translation was ready."""
        def slow(texts):
            self.screen.front = [((80, 80, 500, 150), (200, 200, 200))]
            return [f"T {t}" for t in texts]
        self.worker._translate = slow
        self.look(3)
        self.look()
        self.assertEqual(self.texts() - {"装備を強化する"}, set())


class TestCoveredByOtherText(FollowCase):
    """What comes up has text in the same place, color and size, so the pixels alone look like a new subtitle."""

    def other_text(self):
        self.screen.texts = [("天気予報を見よ", 100, 100), ("地図を広げてみ", 100, 200)]

    def without_reading(self):
        return mock.patch.object(self.worker, "_merge")

    def test_a_changed_subtitle_keeps_its_translation(self):
        self.start()
        self.screen.texts[0] = ("天気予報を見よ", 100, 100)
        with self.without_reading():
            self.look(3)
            self.assertEqual(self.texts(), {"設定を変更する", "装備を強化する"})

    def test_a_window_with_text_on_top(self):
        self.start()
        self.screen.texts[0] = ("天気予報を見よ", 100, 100)
        self.windows.insert(0, Window(2, (50, 50, 500, 150), "Terminal"))
        with self.without_reading():
            self.look()
            self.assertEqual(self.texts(), {"装備を強化する"})

    def test_a_window_that_is_drawn_a_moment_after_it_opened(self):
        self.start()
        self.windows.insert(0, Window(2, (50, 50, 500, 150), "Terminal"))
        self.look(2)
        self.assertEqual(self.texts(), {"設定を変更する", "装備を強化する"})  # still visible, so nothing blinks
        self.screen.texts[0] = ("天気予報を見よ", 100, 100)
        with self.without_reading():
            self.look()
            self.assertEqual(self.texts(), {"装備を強化する"})

    def test_a_window_that_fades_in_hides_at_the_first_sign(self):
        self.start()
        self.windows.insert(0, Window(2, (50, 50, 500, 150), "Terminal"))
        self.screen.color = (60, 64, 72)  # the letters can still be read through it
        self.look()
        self.assertEqual(self.texts(), {"装備を強化する"})

    def test_an_older_reading_does_not_bring_a_text_back_while_a_window_fades_in(self):
        self.start()
        before = self.worker.frame
        found = [b for b in (self.worker._block(p, before) for p in self.screen.scan()) if b]
        self.windows.insert(0, Window(2, (50, 50, 500, 150), "Terminal"))
        self.screen.color = (60, 64, 72)  # the letters can still be read through it
        with self.without_reading():
            self.look()
        self.assertEqual(self.texts(), {"装備を強化する"})
        self.worker._merge(found, before, self.worker.moves)  # it was read before the window came, but is ready now
        self.worker._show()
        self.assertEqual(self.texts(), {"装備を強化する"})

    def test_a_menu_that_sways_over_a_moving_picture_comes_back_without_reading(self):
        """Every label is a little off and has other colors behind it, but together they are surely the same menu."""
        first = [(t, 60 + 260 * (i % 2), 60 + 60 * (i // 2)) for i, t in enumerate(
            ("武器を強化", "防具を合成", "薬を調合", "地図を開く", "船を呼び出す", "手紙を読む"))]
        second = [(t, x, y) for (_, x, y), t in zip(first, ("力の指輪", "守りの盾", "速さの靴", "炎の杖で戦う", "氷の弓を引く", "雷の槍を投げる"))]
        self.screen.texts = first
        for i in range(12):
            self.screen.behind = noise(i)
            self.look()
        self.assertEqual(self.texts(), {t for t, _, _ in first})
        self.screen.texts = second
        for i in range(12, 40):
            self.screen.behind = noise(i)
            self.look(every=0.5)
        self.assertEqual(self.texts(), {t for t, _, _ in second})
        self.screen.texts, self.screen.behind, reads = [(t, x + 2, y - 2) for t, x, y in first], noise(99), self.reads
        with mock.patch.object(self.worker, "_start_reading"):  # only by looking
            self.look(2)
        self.assertEqual((self.texts(), self.reads), ({t for t, _, _ in first}, reads))

    def test_a_text_returns_when_the_window_on_it_has_faded_out(self):
        self.start()
        look = next(b for b in self.shown if b.original == "設定を変更する").look
        self.windows.insert(0, Window(2, (50, 50, 500, 150), "Terminal"))
        self.screen.front = [((50, 50, 500, 150), (200, 200, 200))]
        with self.without_reading():
            self.look(5)
            self.assertEqual(self.texts(), {"装備を強化する"})
            self.windows.pop(0)
            self.screen.front = []
            for shade in (30, 20, 12, 5):  # the letters can be read already, but the window still colors everything
                self.screen.color = tuple(c + shade for c in DARK)
                self.look(every=0.03)
                self.assertEqual(self.texts(), {"装備を強化する"})
            self.screen.color = DARK
            self.look(4, every=0.03)
        after = next(b for b in self.shown if b.original == "設定を変更する").look
        self.assertEqual(after.background, look.background)

    def test_a_late_reading_from_a_fading_window_does_not_color_the_cover(self):
        key = "設定を変更する"
        for misread in (key, "設定を変重する", "設定を変更するロ", "設定を変更するロロロ"):
            for arrives in range(5):
                with self.subTest(misread=misread, arrives=arrives):
                    self.worker.reset()
                    self.windows = [Window(1, (0, 0, W, H), "Page one - Browser")]
                    self.screen = Screen((key, 100, 100), ("装備を強化する", 100, 200))
                    self.look(6)
                    good = next(b for b in self.shown if b.original == key).look.background
                    self.windows.insert(0, Window(2, (50, 50, 500, 150), "Terminal"))
                    self.screen.front = [((50, 50, 500, 150), (200, 200, 200))]
                    with mock.patch.object(self.worker, "_read_if_needed"):  # only the late reading arrives
                        self.look(5)
                        self.windows.pop(0)
                        self.screen.front, self.screen.color = [], tuple(c + 50 for c in DARK)
                        self.look(every=0.03)
                        fading = self.worker.frame
                        self.screen.misread = {key: misread}
                        found = [b for b in (self.worker._block(p, fading) for p in self.screen.scan()) if b]
                        self.screen.color = DARK
                        self.look(arrives, every=0.03)
                        if arrives == 0:
                            self.look(every=0.03)
                        self.worker._merge(found, fading, self.worker.moves)
                        for _ in range(8):
                            self.worker._translate_if_needed()
                            self.worker._take_answers()
                            self.worker._show()
                            for b in self.shown:
                                self.assertEqual(b.look.background, good, b.original)
                            self.look(every=0.03)

    def test_a_text_over_a_video_returns_without_waiting_for_it(self):
        self.start()
        self.windows.insert(0, Window(2, (50, 50, 500, 150), "Terminal"))
        self.screen.front = [((50, 50, 500, 150), (200, 200, 200))]
        with self.without_reading():
            self.look(5)
            self.windows.pop(0)
            self.screen.front = []
            for i in range(8):
                self.screen.color = tuple(c + 12 * (i % 2) for c in DARK)
                self.look()
        self.assertEqual(self.texts(), {"設定を変更する", "装備を強化する"})

    def test_a_new_tab_and_a_title_that_changes_a_little_later(self):
        for late in (False, True):
            with self.subTest(late=late):
                self.screen = Screen(("設定を変更する", 100, 100), ("装備を強化する", 100, 200))
                self.windows = [Window(1, (0, 0, W, H), "Page one - Browser")]
                self.worker.reset()
                self.look(6)
                self.other_text()
                with self.without_reading():
                    if late:
                        self.look()
                    self.windows = [Window(1, (0, 0, W, H), "Page two - Browser")]
                    self.look()
                    self.assertEqual(self.shown, [])

    def test_a_program_that_shows_numbers_or_keeps_changing_its_title(self):
        self.start()
        for i in range(30):
            self.windows = [Window(1, (0, 0, W, H), f"Game {i} FPS " + "|/-"[i % 3])]
            self.look()
        self.screen.texts[0] = ("天気予報を見よ", 100, 100)
        with self.without_reading():
            self.look(2)
            self.assertEqual(self.texts(), {"設定を変更する", "装備を強化する"})

    def test_scrolling_brings_other_text_to_the_same_place(self):
        """The old text left the screen, so it can't be found any more."""
        self.screen.texts = [("設定を変更する", 100, 20), ("天気予報を見よ", 100, 220)]
        self.start()
        self.screen.texts = [("天気予報を見よ", 100, 20)]
        with self.without_reading():
            self.look()
            self.assertNotIn("設定を変更する", self.texts())

    def test_a_new_page_without_any_sign_from_windows(self):
        self.screen.texts = [(t, 100, 100 * i) for i, t in enumerate(("設定を変更", "装備を強化", "仲間と話す", "冒険を記録"), 1)]
        self.start()
        self.screen.texts = [(t, 100, 100 * i) for i, t in enumerate(("天気予報を", "地図を広げ", "電車が来た", "駅前で待つ"), 1)]
        self.screen.front = [((500, 50, 780, 550), (90, 40, 40))]
        with self.without_reading():
            self.look()
            self.assertEqual(self.shown, [])

    def test_the_pause_ends_when_a_window_comes_up(self):
        self.start()
        self.assertFalse(self.worker._pause(0.03))
        self.windows.insert(0, Window(2, (50, 50, 500, 150), "Terminal"))
        started = time.perf_counter()
        self.worker._pause(5)
        self.assertLess(time.perf_counter() - started, 1)

    def test_windows_can_be_listed(self):
        for window in open_windows():  # none on Linux
            self.assertGreater(window.rect[2], window.rect[0])


class TestOtherWays(FollowCase):
    def test_solid_boxes_follow_the_text_too(self):
        config.translate_style = "solid"
        self.start()
        self.assertEqual(len({b.font_px for b in self.shown}), 1)
        self.screen.front = [((80, 80, 500, 150), (200, 200, 200))]
        self.look()
        self.assertEqual(self.texts(), {"装備を強化する"})

    def test_the_box_below_a_region_waits_for_the_new_text(self):
        """It isn't on top of anything, so an old line may stay until the next one is ready."""
        config.translate_area, config.translate_display = "region", "box"
        self.look(6)
        self.assertEqual(len(self.shown), 2)
        self.screen.texts = []
        self.look()
        self.assertEqual(len(self.shown), 2)
        self.look(15)
        self.assertEqual(self.shown, [])


class TestBackgrounds(FollowCase):
    def test_video_behind_the_text_does_not_flicker(self):
        self.screen.behind = noise(0)
        self.look(8)
        for i in range(1, 12):
            self.screen.behind = noise(i)
            self.look()
        self.assertEqual(self.texts(), {"設定を変更する", "装備を強化する"})
        styles = {(b.original, b.look.color, b.look.size, b.font_px) for b in self.shown}
        for i in range(12, 60):
            self.screen.behind = noise(i)
            self.screen.missed = {"設定を変更する"} if i % 3 == 0 else set()
            self.look()
            self.assertEqual({(b.original, b.look.color, b.look.size, b.font_px) for b in self.shown}, styles)

    def test_subtitle_over_a_video_disappears_with_its_text(self):
        self.screen.behind = noise(0)
        for i in range(20):
            self.screen.behind = noise(i)
            self.look()
        self.assertEqual(len(self.shown), 2)
        self.screen.texts, self.screen.behind = [], noise(99)
        self.look()
        self.assertEqual(self.shown, [])

    def test_a_highlighted_menu_item_keeps_its_translation(self):
        self.start()
        self.screen.color = (30, 90, 200)
        for _ in range(3):
            self.look()
            self.assertEqual(len(self.shown), 2)
        self.assertEqual({b.look.background for b in self.shown}, {(30, 90, 200)})

    def test_a_number_that_looks_almost_like_the_last_one(self):
        self.screen = Screen(("残り時間19秒です", 100, 100))
        self.start()
        self.screen.texts = [("残り時間18秒です", 100, 100)]
        with mock.patch.object(watch.Watched, "compare", lambda *_: watch.SAME):  # as if the pixels didn't tell
            self.look(8)
        self.assertEqual({b.translated for b in self.shown}, {"T 残り時間18秒です"})
        self.assertEqual(self.asked, [])

    def test_the_cover_follows_its_background_while_a_video_plays_elsewhere(self):
        self.start()
        self.screen.behind = np.full((H, W, 3), DARK, np.uint8)
        self.screen.behind[80:140, 60:500] = (120, 124, 132)  # as after a window that faded away
        for i in range(8):
            self.screen.behind[300:] = noise(i)[300:]
            self.look()
        look = next(b for b in self.shown if b.original == "設定を変更する").look
        self.assertLess(max(abs(a - b) for a, b in zip(look.background, (120, 124, 132))), 12)

    def test_a_slip_between_two_equal_readings_does_not_delay_a_translation(self):
        self.screen = Screen(("設定を変更する", 100, 100))
        readings = iter(["設定を変更する", "説走を変更する", "設定を変更する"])
        scan = self.screen.scan

        def scan_with_slip(image=None):
            self.screen.misread = {"設定を変更する": next(readings, "説走を変更する")}
            return scan(image)
        self.screen.scan = scan_with_slip
        for i in range(60):
            self.screen.behind = noise(i)
            self.look()
            if self.reads == 3:
                self.look()
                break
        self.assertEqual({b.translated for b in self.shown}, {"T 設定を変更する"})

    def over_a_video(self, engine, looks=40):
        """What was asked and what was shown at the end of each look, until the first text is shown."""
        steps = []
        with mock.patch.object(self.worker, "effective_engine", lambda: engine):
            for i in range(looks):
                self.screen.behind = noise(i)
                self.look()
                steps.append((self.reads, len(self.asked), len(self.shown)))
                if self.shown:
                    break
        return steps

    def test_the_offline_translator_starts_before_a_text_is_certain(self):
        steps = self.over_a_video(worker_module.Offline.NAME)
        self.assertTrue(any(reads == 1 and asked and not shown for reads, asked, shown in steps), steps)
        self.assertEqual(steps[-1][0], 2)  # shown only after the second reading
        self.assertEqual(len(self.asked), len(set(self.asked)))  # and never asked twice

    def test_an_online_translator_only_gets_text_that_is_certain(self):
        steps = self.over_a_video("DeepL (your API key)")
        self.assertFalse(any(asked for reads, asked, _ in steps if reads < 2), steps)
        self.assertTrue(self.shown)

    def test_pieces_and_other_boxes_of_the_same_text_change_nothing(self):
        """The OCR may read a part of a complicated character once more, or draw a larger box around the same text."""
        self.start()
        (kept, place) = next((b, tuple(b.spot.rect)) for b in self.shown if b.original == "設定を変更する")
        scan = self.screen.scan

        def with_a_piece(image):
            found = scan(image)
            box = BoundingBox((100 + 7.05 * SIZE) / W, (100 + .1 * SIZE) / H, .5 * SIZE / W, .5 * SIZE / H)
            tall = found[0].box
            found[0] = Paragraph(found[0].full_text, [Word(w.text, "", BoundingBox(w.box.center_x, w.box.center_y - .3 * SIZE / H, w.box.width, 1.7 * SIZE / H))
                                                      for w in found[0].words], BoundingBox(tall.center_x, tall.center_y, tall.width, 1.7 * SIZE / H), False)
            return found + [Paragraph("人", [Word("人", "", box)], box, False)]
        self.screen.scan = with_a_piece
        for n in range(50):
            self.screen.behind = noise(n)
            self.look()
            self.assertEqual(self.texts(), {"設定を変更する", "装備を強化する"})
        now = next(b for b in self.shown if b.original == kept.original)
        self.assertEqual(tuple(now.spot.rect), place)
        self.assertEqual(self.asked, [])

    def test_a_text_that_was_misread_first_is_never_shown_wrongly(self):
        readings = iter(["説走を変更する"])
        scan = self.screen.scan

        def scan_with_slip(image=None):
            self.screen.misread = {"設定を変更する": next(readings, "設定を変更する")}
            return scan(image)
        self.screen.scan = scan_with_slip
        self.over_a_video(worker_module.Offline.NAME)
        self.assertNotIn("T 説走を変更する", {b.translated for b in self.shown})

    def test_new_text_over_a_video_is_read_at_once(self):
        """Not only at the usual time, but only when the OCR runs on this PC."""
        for local in (True, False):
            with self.subTest(local=local):
                self.worker.reset()
                self.worker.ocr_processor.ocr_backend.runs_locally = local
                self.screen = Screen()
                for i in range(80):
                    before = self.reads
                    self.screen.behind = noise(i) // 3  # moves, but gently
                    self.look()
                    if i > 40 and self.reads > before:
                        break
                else:
                    self.fail("the video was never read")
                before, self.screen.texts = self.reads, [("設定を変更する", 100, 100), ("装備を強化する", 100, 200)]
                for i in range(4):
                    self.screen.behind = noise(100 + i) // 3
                    self.look(every=0.11)
                self.assertEqual(self.reads > before, local)

    def test_a_number_that_is_only_misread_changes_nothing(self):
        self.screen = Screen(("残り時間19秒です", 100, 100))
        self.start()
        self.screen.misread = {"残り時間19秒です": "残り時間18秒です"}
        reads = self.reads
        for i in range(12):  # something else on the screen changes, so it is read again and again
            self.screen.front = [((500, 300 + 20 * (i % 2), 700, 400), (90, 160, 90))]
            self.look()
        self.assertGreater(self.reads, reads + 1)
        self.assertEqual({b.translated for b in self.shown}, {"T 残り時間19秒です"})

    def test_countdown_stays_and_gets_the_new_number(self):
        self.screen = Screen(("残り時間19秒です", 100, 100))
        self.start()
        self.screen.texts = [("残り時間18秒です", 100, 100)]
        seen = []
        for _ in range(4):
            self.look()
            seen.append([b.translated for b in self.shown])
        self.assertTrue(all(len(s) == 1 for s in seen), seen)
        self.assertEqual((seen[-1], self.asked), (["T 残り時間18秒です"], []))


    def test_a_digit_that_did_not_change_is_misread(self):
        """82 became 81, but the OCR reads 31, every time it gets this very picture."""
        self.screen = Screen(("残り時間82秒です", 100, 100))
        self.start()
        scan, wrong = self.screen.scan, []

        def scan_with_slip(image=None):
            moved = not np.array_equal(np.asarray(image), self.screen.picture())
            self.screen.misread = {} if moved else {"残り時間81秒です": "残り時間31秒です"}
            wrong.append(not moved)
            found = scan(image)

            def shifted(o):
                return replace(o, box=replace(o.box, center_x=o.box.center_x - worker_module.NUDGE / W))
            return [replace(shifted(p), words=[shifted(w) for w in p.words]) for p in found] if moved else found
        self.screen.scan = scan_with_slip
        self.screen.texts = [("残り時間81秒です", 100, 100)]
        seen = []
        for _ in range(10):
            self.look()
            seen.append([b.translated for b in self.shown])
        self.assertEqual(wrong[:2], [True, False])  # it was misread, and then it got another picture
        self.assertAlmostEqual(self.worker.blocks[0].x * W, 100, delta=0.6)  # and its place is still right
        self.assertTrue(all(s in (["T 残り時間82秒です"], ["T 残り時間81秒です"]) for s in seen), seen)
        self.assertEqual(seen[-1], ["T 残り時間81秒です"])

    def test_several_digits_that_really_change(self):
        """Also when they change so fast that the OCR never reads the same number twice."""
        self.screen = Screen(("残り時間80秒です", 100, 100))
        self.start()
        for number in (79, 58, 46, 37, 25):
            self.screen.texts = [(f"残り時間{number}秒です", 100, 100)]
            self.look(4)
            self.assertEqual([b.translated for b in self.shown], [f"T 残り時間{number}秒です"])
        self.assertEqual(self.asked, [])


class TestSwaying(FollowCase):
    """Menus in games are never quite still: labels float and glow while something moves behind them."""

    def test_labels_that_float_up_and_down_keep_their_translation(self):
        self.start()
        texts = list(self.screen.texts)
        for i in range(60):
            self.screen.behind = noise(i) // 3
            self.screen.texts = [(t, x, y + round(5 * np.sin(i * 0.9 + x + y))) for t, x, y in texts]
            self.look()
            self.assertEqual(self.texts(), {"設定を変更する", "装備を強化する"}, f"look {i}")
        self.assertEqual(self.asked, [])

    def test_a_label_that_stops_a_few_pixels_away_takes_its_translation_along(self):
        self.start()
        self.screen.texts = [(t, x, y + 5) for t, x, y in self.screen.texts]
        for _ in range(8):
            self.look()
            self.assertEqual(self.texts(), {"設定を変更する", "装備を強化する"})
        for b in self.shown:
            _, x, y = next(t for t in self.screen.texts if t[0] == b.original)
            self.assertLess(max(abs(b.look.box[0] - x), abs(b.look.box[1] - y)), 3)
        self.assertEqual(self.asked, [])

    def test_the_cover_keeps_up_with_what_moves_behind_the_text(self):
        self.screen.behind = np.full((H, W, 3), (40, 40, 60), np.uint8)
        self.start()
        for i in range(40):  # it slowly gets brighter, but the letters stay readable
            self.screen.behind = np.full((H, W, 3), (40 + 2 * i, 40, 60), np.uint8) + (noise(i) // 16)
            self.look()
        for b in self.shown:
            there = self.screen.behind[85:95, 90:260].reshape(-1, 3).mean(axis=0)
            self.assertLess(np.abs(np.subtract(b.look.background, there)).max(), 14)
        self.assertEqual(self.texts(), {"設定を変更する", "装備を強化する"})


class TestReadings(FollowCase):
    def test_text_in_a_window_is_never_joined_with_the_page_behind_it(self):
        page, front = Window(1, (0, 0, W, H), "Page"), Window(2, (300, 50, 700, 400), "Window")
        self.windows = [front, page]
        self.screen = Screen(("設定を変更する装備を強化する", 160, 100))  # the OCR takes both for one line
        self.look(8)
        self.assertEqual(self.texts(), {"設定を変更する", "装備を強化する"})

    def test_a_letter_of_another_language_is_only_a_drawing(self):
        self.screen = Screen(("수", 100, 100), ("設定を変更する", 100, 200))
        self.look(8)
        self.assertEqual(self.texts(), {"設定を変更する"})
        for source, text, expected in (("auto", "수", True), ("ko", "수", True), ("zh", "수", False), ("ja", "武器", True),
                                       ("ko", "武器", True), ("zh", "武器", True), ("ja", "10:02", False)):
            with self.subTest(source=source, text=text):
                self.assertEqual(worker_module._has_source_text(text, source), expected)


class TestSeenBefore(FollowCase):
    """A menu that is opened again shows its translations without waiting for the OCR or the translator."""
    FIRST = ("設定を変更する", 100, 100), ("装備を強化する", 100, 200)
    SECOND = ("仲間を呼ぶ", 100, 100), ("道具を使う", 100, 200)

    def setUp(self):
        super().setUp()
        self.start()
        self.screen.texts = list(self.SECOND)
        self.look(12)
        self.assertEqual(self.texts(), {"仲間を呼ぶ", "道具を使う"})
        self.reads, self.asked = 0, []

    def test_it_is_there_at_the_first_look(self):
        for texts in (self.FIRST, self.SECOND, self.FIRST):
            self.screen.texts = list(texts)
            self.look()
            self.assertEqual(self.texts(), {t for t, _, _ in texts})
            self.look(10)
            self.assertEqual(self.texts(), {t for t, _, _ in texts})
        self.assertEqual(self.asked, [])

    def test_also_much_later_and_over_a_moving_picture(self):
        self.screen.texts = []
        self.look(3)
        self.assertEqual(self.texts(), set())
        self.now += 100
        self.screen.texts = list(self.FIRST)
        self.look()
        self.assertEqual(self.texts(), {"設定を変更する", "装備を強化する"})
        for i in range(8):
            self.screen.behind = noise(i) // 2
            self.screen.texts = list((self.FIRST, self.SECOND)[i % 2])
            self.look()
            self.assertEqual(self.texts(), {t for t, _, _ in self.screen.texts})

    def test_what_is_remembered_takes_little_memory(self):
        """It has a limit in megabytes, because one large text needs as much as many small ones."""
        self.assertEqual(self.worker.remembered.keys(), self.worker.remembered_bytes.keys())
        for b in self.worker.remembered.values():
            self.assertEqual((b.watched.gray, b.around, b.paragraph), (None, None, None))
            self.assertIs(b.watched.last, b.watched.first)
        largest = max(self.worker.remembered_bytes.values())
        with mock.patch.object(worker_module, "REMEMBERED_SIZE", 1.5 * largest / (W * H * 4)):
            for i in range(6):
                self.screen.texts = list((self.FIRST, self.SECOND)[i % 2])
                self.look(10)
                self.assertEqual(self.texts(), {t for t, _, _ in self.screen.texts})
                self.assertLessEqual(sum(self.worker.remembered_bytes.values()), 1.5 * largest)
                self.assertEqual(self.worker.remembered.keys(), self.worker.remembered_bytes.keys())

    def test_a_text_that_was_dragged_elsewhere_is_only_there(self):
        for x in (100, 180, 250, 250, 250, 250):
            self.screen.texts = [(t, x, y) for t, _, y in self.SECOND]
            self.look()
        self.assertTrue(all(abs(b.watched.rect[0] - min(r[0] for r in b.lines)) < 25
                            for b in self.worker.remembered.values()))
        for _ in range(20):
            self.look()
            self.assertEqual(len(self.shown), len({b.original for b in self.shown}))
            for b in self.shown:
                self.assertTrue(all(r[0] >= 240 for r in b.lines), b.lines)
        self.assertEqual(self.texts(), {"仲間を呼ぶ", "道具を使う"})

    def test_only_if_every_letter_is_the_same(self):
        self.screen.texts = [("設定を変更した", 100, 100), ("装備を強化するか", 100, 200)]  # another end, and one letter more
        self.look()
        self.assertFalse(self.texts() & {"設定を変更する", "装備を強化する"})
        self.look(12)
        self.assertEqual(self.texts(), {"設定を変更した", "装備を強化するか"})

    def test_not_in_another_language(self):
        self.worker.reset()
        self.screen.texts = list(self.FIRST)
        self.look(8)
        self.assertEqual(set(self.asked), {"設定を変更する", "装備を強化する"})


class TestNoFlicker(FollowCase):
    """The rule: decide by the text, not by the background, and never show a gap between two translations."""

    def record(self, looks):
        """What the overlay shows at each look, with the size and place of everything."""
        seen = []
        for _ in range(looks):
            self.look()
            seen.append({b.translated: (b.spot.px, b.spot.rect) for b in self.shown})
        return seen

    def test_the_old_translation_stays_until_the_new_one_is_ready(self):
        self.start()
        answers = {}
        self.worker._translate = lambda texts: [answers.get(t, "") for t in texts]
        self.screen.texts[0] = ("北の森へ向かえよ", 100, 100)
        before = self.record(1)[0]
        with mock.patch.object(self.worker, "_translate_if_needed"):  # the translator is still busy
            self.assertEqual(self.record(15), [before] * 15)
        answers["北の森へ向かえよ"] = "Go north"
        seen = [set(s) for s in self.record(8)]
        self.assertTrue(all(len(s) == 2 for s in seen), seen)  # never a gap, never both
        self.assertEqual(seen[-1], {"Go north", "T 装備を強化する"})

    def test_the_color_only_changes_when_the_letters_changed_color(self):
        old = looks.Look([(0, 0, 100, 20)], 20, WHITE, DARK)
        bright = looks.Look([(0, 0, 100, 20)], 20, WHITE, (240, 240, 240))
        self.assertEqual(looks.with_background(old, bright, recolored=False).color, WHITE)
        self.assertEqual(looks.with_background(old, bright, recolored=True).color, (0, 0, 0))
        back = looks.with_background(looks.with_background(old, bright), old, recolored=False)
        self.assertEqual(back.color, WHITE)

    def test_text_is_found_again_after_scrolling_for_a_long_time(self):
        self.start()
        for i in range(20):
            self.screen.behind = noise(i)
            self.screen.texts = [(t, 100, 100 + 100 * n + 7 * i) for n, t in enumerate(("設定を変更する", "装備を強化する"))]
            self.look()
        self.screen.behind = None
        self.look(3)
        self.assertEqual((self.texts(), self.asked), ({"設定を変更する", "装備を強化する"}, []))

    def test_the_first_typed_character_keeps_the_old_translation(self):
        self.start()
        before = self.texts()
        self.screen.texts[0], self.screen.ink = ("北", 100, 100), (190, 190, 190)
        with mock.patch.object(self.worker, "_merge"):  # not read yet
            self.look()
        self.assertIn("設定を変更する", before & self.texts())

    def test_one_text_that_turns_into_two_is_swapped_in_one_step(self):
        self.start()
        old = next(b for b in self.worker.blocks if b.original == "設定を変更する")
        parts = [worker_module.replace(old, original=t, translated="", uid=uid, replaces=(old.uid,))
                 for t, uid in (("設定を", 9001), ("変更する", 9002))]
        self.worker.blocks += parts
        sent = []
        self.worker.signals.result.connect(lambda _, blocks: sent.append({b.translated for b in blocks}))
        for answer in ({"設定を": "Settings"}, {"変更する": "change"}):
            self.worker._translated(answer)
            self.worker._show()
        self.assertEqual(sent, [{"T 設定を変更する", "T 装備を強化する"}, {"Settings", "change", "T 装備を強化する"}])

    def test_uncovered_text_looks_exactly_as_before(self):
        self.start()
        before = self.record(1)[0]
        self.screen.front = [((180, 80, 500, 150), (90, 40, 40))]
        self.look(40)  # longer than the visible rest is ignored
        self.screen.front = []
        self.assertEqual(self.record(6)[-1], before)
        self.assertEqual(self.asked, [])

    def test_text_that_changes_while_it_is_read_is_not_shown_twice(self):
        self.start()
        found = self.worker._read(self.worker.frame, self.worker.moves)
        for b in self.worker.blocks:
            b.doubt_since = self.now
        self.worker._merge(*found)
        self.assertEqual(len(self.worker.blocks), 2)

    def test_removed_once_when_the_text_is_gone(self):
        self.start()
        del self.screen.texts[0]
        seen = [set(s) for s in self.record(5)]
        self.assertEqual(seen, [{"T 装備を強化する"}] * 5)

    def test_missed_reads_over_a_video_change_nothing(self):
        for i in range(12):
            self.screen.behind = noise(i)
            self.look()
        before = self.record(1)[0]
        self.assertEqual(len(before), 2)
        for i in range(24):
            self.screen.behind = noise(100 + i)
            self.screen.missed = {"設定を変更する"} if i % 3 else set()
            self.assertEqual(self.record(1), [before], i)

    def test_a_window_passing_over_a_text_does_not_translate_the_rest_of_it(self):
        self.start()
        self.screen.front = [((180, 80, 500, 150), (90, 40, 40))]
        visible = Screen(("設定を変", 100, 100), ("装備を強化する", 100, 200))  # what the OCR can still see
        reads = self.reads
        with mock.patch.object(self.screen, "scan", visible.scan):
            for _ in range(15):
                self.look()
                self.assertEqual(self.texts(), {"装備を強化する"})
        self.assertGreater(self.reads, reads)
        self.screen.front = []
        self.look(3)
        self.assertEqual(self.texts(), {"設定を変更する", "装備を強化する"})
        self.assertEqual(self.asked, [])


class TestTypewriter(FollowCase):
    def test_waits_until_the_text_is_complete(self):
        text = "設定を変更する"
        for n in range(2, len(text) + 1):
            self.screen.texts = [(text[:n], 100, 100)]
            self.look()
        self.look(6)
        self.assertEqual(self.asked, [text])

    def test_longer_text_replaces_the_translation_without_a_gap(self):
        self.screen = Screen(("設定を", 100, 100))
        self.start()
        self.screen.texts = [("設定を変更する", 100, 100)]
        for _ in range(6):
            self.look()
            self.assertEqual(len(self.shown), 1)
        self.assertEqual(self.texts(), {"設定を変更する"})


class TestThreads(FollowCase):
    def test_translations_appear_one_by_one_and_hiding_never_waits(self):
        go_on = threading.Event()
        self.addCleanup(go_on.set)

        def slow(texts):
            self.worker.on_ready(texts[0], "First")
            go_on.wait(10)
            return ["First", "Second"]
        self.worker._translate = slow
        self.worker.pools = [worker_module.ThreadPoolExecutor(1) for _ in range(2)]
        self.worker._sct = N(grab=lambda area: self.screen.shot(), close=lambda: None)

        def wait_for(done):
            end = time.monotonic() + 8
            while not done() and time.monotonic() < end:
                self.look()
                time.sleep(0.005)
            self.assertTrue(done())
        with mock.patch.object(config, "translate_engine", engines.Offline.NAME):
            wait_for(lambda: [b.translated for b in self.shown] == ["First"])
            self.screen.front = [((80, 80, 500, 150), (200, 200, 200))]
            self.look()  # the translator is still busy
            self.assertEqual(self.shown, [])
            go_on.set()
            wait_for(lambda: [b.translated for b in self.shown] == ["Second"])
        for pool in self.worker.pools:
            pool.shutdown()

    def test_offline_translator_tells_about_each_text(self):
        translator, told = offline.OfflineTranslator(), []
        translator._running, translator._url = lambda: True, "http://pc"
        translator._translate_one = lambda url, text, target, context: text.upper()
        answers = translator.translate_many(["a", "b"], "English", on_ready=lambda *a: told.append(a))
        self.assertEqual((answers, sorted(told)), (["A", "B"], [("a", "A"), ("b", "B")]))


class TestStyle(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])

    def look(self, y, size=20.0, color=WHITE, **more):
        values = dict(lines=[(100, y, 200, y + 20)], size=size, color=color, background=DARK, align="left",
                      room=(90, y - 5, 500, y + 25))
        return looks.Look(**{**values, **more})

    def test_a_menu_gets_one_size_and_color(self):
        menu = [self.look(40, 20), self.look(80, 23.5, (225, 226, 228)), self.look(120, 19, (240, 240, 240))]
        yellow = self.look(160, 20, (255, 210, 60))
        found = looks.match_styles(menu + [yellow])
        self.assertEqual({(f.size, f.color) for f in found[:3]}, {(20, WHITE)})
        self.assertEqual(found[3].color, (255, 210, 60))

    def test_a_glow_that_was_taken_for_the_letters(self):
        patch = np.zeros((4, 4, 4), np.uint8)
        menu = [self.look(40 * i, patch=patch) for i in range(1, 4)] + [self.look(160, color=(90, 90, 110), patch=patch)]
        self.assertEqual({l.color for l in looks.match_styles(menu)}, {WHITE})
        dimmed = looks.match_styles(menu[:3] + [self.look(160, color=(160, 160, 160), patch=patch)])
        self.assertEqual(dimmed[3].color, (160, 160, 160))  # what can't be chosen now stays gray

    def test_a_heading_stays_larger(self):
        found = looks.match_styles([self.look(40, 34), self.look(90, 20)])
        self.assertEqual([f.size for f in found], [34, 20])

    def test_a_chat_line_beside_a_larger_title_follows_the_chat(self):
        title = self.look(80, 25.0, lines=[(100, 80, 400, 105)])
        chat = self.look(40, 20.0, lines=[(800, 40, 1000, 60)])
        new = self.look(80, 21.0, lines=[(800, 82, 1000, 103)])
        self.assertEqual(looks.match_styles([new], [title, chat])[0].size, 20.0)

    def test_labels_in_buttons_below_each_other_are_centered(self):
        """Labels of about the same length also line up on the left, by accident."""
        buttons = [self.look(y, lines=[(x, y, 1000 - x, y + 20)], room=(300, y - 10, 700, y + 30), align="")
                   for y, x in ((40, 400), (100, 403), (160, 430))]
        looks.set_alignment(buttons, 1000)
        self.assertEqual({b.align for b in buttons}, {"center"})

    def test_new_text_follows_what_is_already_shown(self):
        shown = self.look(40, 21.0, (245, 245, 245))
        found = looks.match_styles([self.look(80, 20)], [shown])
        self.assertEqual((found[0].size, found[0].color), (21.0, (245, 245, 245)))

    def test_always_readable(self):
        for color in ((60, 60, 70), (90, 90, 90), (40, 44, 52)):
            found = looks.match_styles([self.look(40, color=color)])[0]
            self.assertGreaterEqual(looks.contrast(found.color, found.background), 4.5)

    def block(self, text, y, **more):
        return worker_module.TranslatedBlock("字", text, 0, 0, 1, 1, self.look(y, **more))

    def test_one_font_size_per_menu_that_never_changes_later(self):
        area, font = QRectF(0, 0, W, H), blend.overlay_font()
        menu = [self.block("Save", 40), self.block("Return to the title screen", 80), self.block("Load", 120)]
        first = blend.arrange(menu, 1.0, font, area)
        self.assertEqual(len({p.font_px for p in first}), 1)
        for p in first:
            p.block.font_px = p.font_px
        places = [QRectF(p.rect) for p in first]
        more = menu + [self.block("Options", 160)]
        second = blend.arrange(more, 1.0, font, area, first)
        self.assertEqual({p.font_px for p in second}, {first[0].font_px})
        self.assertEqual([p.rect for p in second[:3]], places)


class TestCovers(unittest.TestCase):
    def test_a_cover_never_reaches_onto_the_window_next_to_the_text(self):
        image = np.full((100, 300, 3), DARK, np.uint8)
        image[40:60, 50:110][np.kron(np.ones((1, 3), bool), letter("字"))] = WHITE
        image[:, 112:] = (200, 60, 60)
        found = looks.read_look(image, [(50, 40, 114, 60)], 20)
        self.assertLessEqual(found.covers[0][2], 112)
        self.assertLess(found.covers[0][0], 50)

    def test_boxes_that_the_ocr_turned_around(self):
        from meikipop.ocr.providers.screenai.provider import _to_box
        turned = N(x=317, y=251, width=23, height=55, angle=-90.0)
        with mock.patch.object(config, "translate_enabled", True):
            box = _to_box(turned, 1000, 1000)
        self.assertEqual([round(v * 1000, 1) for v in (box.center_x, box.center_y, box.width, box.height)],
                         [344.5, 239.5, 55, 23])
        with mock.patch.object(config, "translate_enabled", False):
            box = _to_box(turned, 1000, 1000)
        self.assertEqual((round(box.width * 1000), round(box.height * 1000)), (23, 55))


class TestWatched(unittest.TestCase):
    def test_the_edge_of_a_window_over_a_part_of_every_letter(self):
        """As dark as the letters themselves, or bright. Without it, the text is there again."""
        screen = Screen()
        screen.texts = [("新しい図書館が開館", 100, 100)]
        pixels = screen.picture()
        size = SIZE
        text = watch.Watched(pixels, [(100, 100, 100 + 9 * size, 100 + size)], size)
        self.assertTrue(text.is_at(pixels, 0, 0))
        rows = np.flatnonzero((np.abs(pixels[100:100 + size, 100:100 + 9 * size, :3].astype(int) - pixels[2, 2, :3]) > 60).any(axis=(1, 2)))
        top, bottom = 100 + rows[0], 100 + rows[-1] + 1
        for color in (tuple(int(v) for v in text.color), (150, 60, 200)):
            for a, b in ((60, top + round((bottom - top) * .3)), (bottom - round((bottom - top) * .3), 160)):
                covered = pixels.copy()
                covered[a:b, 60:500, :3] = color
                self.assertFalse(text.is_at(covered, 0, 0), (color, a, b))

    def test_no_letters_and_the_edges_of_the_screen(self):
        flat = np.full((60, 80, 4), 90, np.uint8)
        self.assertEqual(watch.Watched(flat, [(0, 0, 80, 60)], 20).compare(flat), watch.SAME)
        self.assertFalse(watch.Watched(flat, [(90, 0, 99, 20)], 20).ok)

    def test_new_words_of_a_caption_are_not_a_window(self):
        screen = Screen()
        screen.texts = [("今日は", 100, 100)]
        before = screen.picture()[:, :, :3]
        screen.texts = [("今日はいい天気", 100, 100)]
        words = screen.picture()[:, :, :3]
        area = (90, 90, 500, 140)
        old, new = (watch.cut(p, area) for p in (before, words))
        self.assertTrue(watch.are_strokes(old, new, watch.changed_areas(old, new, area), area))
        menu = before.copy()
        menu[60:200, 250:400] = (120, 60, 60)
        menu = watch.cut(menu, area)
        self.assertFalse(watch.are_strokes(old, menu, watch.changed_areas(old, menu, area), area))

    def test_the_soft_shadow_of_a_window_nearby_covers_nothing(self):
        before = np.full((60, 400, 3), 250, np.uint8)
        shadow = (before * np.linspace(0.7, 1, 60)[:, None, None]).astype(np.uint8)
        self.assertEqual(watch.changed_areas(before, shadow, (0, 0, 400, 60)), ())
        self.assertEqual(watch.changed_areas(shadow, before, (0, 0, 400, 60)), ())
        # A film that shines through a dark dialogue box a little
        box = np.full_like(before, 18)
        film = box.copy()
        film[..., 2] += np.linspace(0, 30, 400).astype(np.uint8)
        self.assertEqual(watch.changed_areas(box, film, (0, 0, 400, 60)), ())
        # A tooltip of nearly the same color has an edge
        film[10:50, 100:300] = 45
        self.assertTrue(watch.changed_areas(box, film, (0, 0, 400, 60)))
        window = before.copy()
        window[:30] = 200  # a gray one, with an edge
        self.assertTrue(watch.changed_areas(before, window, (0, 0, 400, 60)))
        window[:] = (90, 60, 30)
        self.assertTrue(watch.changed_areas(before, window, (0, 0, 400, 60)))

    def test_a_blinking_text_cursor_nearby_is_ignored(self):
        before = np.full((40, 200, 3), 255, np.uint8)
        after = before.copy()
        after[10:30, 50:52] = 0
        self.assertFalse(watch.area_changed(before, after))
        after[10:30, 50:120] = 0
        self.assertTrue(watch.area_changed(before, after))


if __name__ == "__main__":
    unittest.main()
