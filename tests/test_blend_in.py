"""The "Blend In" translation style. The screens are drawn here, so nothing real is read or saved."""
import tests  # first: a temporary settings folder, and hands off the mouse

import threading
import unittest
from types import SimpleNamespace
from unittest import mock

import cv2
import numpy as np
from PyQt6.QtCore import QRectF
from PyQt6.QtGui import QFont, QImage, QPainter
from PyQt6.QtWidgets import QApplication

from meikipop.config.config import Config, config
from meikipop.gui import blend
from meikipop.gui.translate_overlay import InPlaceOverlay
from meikipop.ocr.interface import BoundingBox, Paragraph, Word
from meikipop.translate import look as looks
from meikipop.translate import worker as worker_module
from meikipop.translate.worker import TranslatedBlock, TranslateWorker

WIDTH, HEIGHT = 600, 300
GREY, WHITE, BLUE = (40, 44, 52), (250, 250, 250), (30, 90, 200)


def screen(color=GREY):
    return np.full((HEIGHT, WIDTH, 3), color, np.uint8)


def busy_screen(seed=1):
    """Coarse colored noise, like a detailed game scene."""
    small = np.random.default_rng(seed).integers(0, 160, (HEIGHT // 10, WIDTH // 10, 3), np.uint8)
    return small.repeat(10, axis=0).repeat(10, axis=1)


def write(image, x, y, count, size=20, color=WHITE, outline=None):
    """Pretend characters: crosses that fill most of a square. Returns the box of the line."""
    for i in range(count):
        left = x + i * size
        strokes = ((y + size // 2 - 2, y + size // 2 + 2, left + 1, left + size - 1),
                   (y + 1, y + size - 1, left + size // 2 - 2, left + size // 2 + 2))
        for grow, c in ((2, outline), (0, color)):
            if c is not None:
                for a, b, c0, c1 in strokes:
                    image[a - grow:b + grow, c0 - grow:c1 + grow] = c
    return x, y, x + count * size, y + size


def read(image, *lines, size=20, **more):
    return looks.read_look(image, list(lines), size, **more)


def close(a, b, by=12):
    return max(abs(int(x) - int(y)) for x, y in zip(a, b)) <= by


def paragraph(lines, vertical=False, size=20):
    words = []
    for x, y, count in lines:
        for i in range(count):
            left, top = (x, y + i * size) if vertical else (x + i * size, y)
            words.append(Word("字", "", BoundingBox((left + size / 2) / WIDTH, (top + size / 2) / HEIGHT,
                                                   size * 0.9 / WIDTH, size * 0.9 / HEIGHT)))
    return Paragraph("字" * len(words), words, BoundingBox(0.5, 0.5, 0.5, 0.5), vertical)


class TestLines(unittest.TestCase):
    def test_finds_lines_and_size_from_the_characters(self):
        lines, size, vertical = looks.text_lines(paragraph([(50, 40, 8), (50, 70, 3)]), WIDTH, HEIGHT)
        self.assertEqual(len(lines), 2)
        self.assertAlmostEqual(size, 20, delta=1)
        self.assertFalse(vertical)

    def test_vertical_columns(self):
        lines, size, vertical = looks.text_lines(paragraph([(200, 40, 6), (170, 40, 4)], True), WIDTH, HEIGHT)
        self.assertEqual(len(lines), 2)
        self.assertAlmostEqual(size, 20, delta=1)
        self.assertTrue(vertical)

    def test_works_without_character_boxes(self):
        p = Paragraph("字", [], BoundingBox(0.5, 0.5, 0.2, 0.1), False)
        self.assertEqual(looks.text_lines(p, WIDTH, HEIGHT)[0], [(240, 135, 360, 165)])


class TestReadLook(unittest.TestCase):
    def test_plain_background_and_letter_color(self):
        image = screen()
        found = read(image, write(image, 100, 100, 6, color=(255, 210, 60)))
        self.assertIsNone(found.patch)
        self.assertIsNone(found.outline)
        self.assertEqual(found.background, GREY)
        self.assertTrue(close(found.color, (255, 210, 60)), found.color)

    def test_outlined_subtitle_on_a_busy_background(self):
        image = busy_screen()
        found = read(image, write(image, 100, 100, 8, size=30, outline=(0, 0, 0)), size=30)
        self.assertIsNotNone(found.patch)
        self.assertTrue(close(found.color, WHITE), found.color)
        self.assertGreater(looks.contrast(found.color, found.outline), 7)

    def test_soft_cover_hides_the_letters(self):
        image = busy_screen()
        box = write(image, 100, 100, 8, size=30, outline=(0, 0, 0))
        found = read(image, box, size=30)
        x, y = found.patch_at
        covered = found.patch[box[1] - y:box[3] - y, box[0] - x:box[2] - x]
        self.assertTrue((covered[..., 3] == 255).all())
        self.assertLess(covered[..., :3].max(), 200)  # nothing is left of the white letters

    def test_soft_cover_also_hides_a_letter_that_the_ocr_missed(self):
        for missed, parts in ((7, [(0, 7)]), (0, [(1, 8)]), (4, [(0, 4), (5, 8)])):
            with self.subTest(missed=missed):
                image = busy_screen(missed)
                write(image, 100, 100, 8, size=30, outline=(0, 0, 0))
                found = read(image, *((100 + 30 * a, 100, 100 + 30 * b, 130) for a, b in parts), size=30)
                x, y = found.patch_at
                letter = found.patch[100 - y:130 - y, 102 + 30 * missed - x:128 + 30 * missed - x]
                self.assertTrue((letter[..., 3] == 255).all())
                self.assertLess(letter[..., :3].max(), 200)
                beyond = found.patch[:, :max(0, 80 - x)], found.patch[:, 360 - x:]  # nothing more than the text
                self.assertEqual(sum(int(p[..., 3].sum()) for p in beyond), 0)

    def test_translation_is_readable_when_the_letter_color_is_unclear(self):
        found = read(screen((128, 128, 128)), (100, 100, 200, 120))
        self.assertGreater(looks.contrast(found.color, found.background), looks.MIN_CONTRAST)

    def test_covers_strokes_that_the_ocr_box_cut_off_but_not_a_frame(self):
        image = screen()
        image[60:62, :] = WHITE  # a frame above the text
        x0, y0, x1, y1 = write(image, 100, 100, 6)
        found = read(image, (x0, y0, x1 - 8, y1 - 4))
        self.assertGreaterEqual(found.box[2] + found.pad, x1 - 1)
        self.assertGreaterEqual(found.box[3] + found.pad, y1 - 1)
        self.assertGreater(found.box[1], 62)

    def test_room_stops_at_the_edge_of_a_button(self):
        image = screen()
        image[80:140, 80:300] = BLUE
        left, top, right, bottom = read(image, write(image, 150, 100, 4)).room
        self.assertTrue(80 <= left < 100 and 280 < right <= 300 and top >= 80 and bottom <= 140)

    def test_text_at_the_edges_and_outside_of_the_screen(self):
        image = screen()
        self.assertIsNotNone(read(image, (0, 0, WIDTH, HEIGHT)))
        self.assertIsNotNone(read(image, (-10, -5, 30, 15)))
        self.assertIsNone(read(image, (WIDTH + 5, 0, WIDTH + 50, 20)))


class TestAlignment(unittest.TestCase):
    def aligned(self, image, *texts):
        found = [read(image, *lines) for lines in texts]
        looks.set_alignment(found, WIDTH)
        return [f.align for f in found]

    def test_menu_is_left_and_button_is_centered(self):
        image = screen()
        menu = [[write(image, 40, 40 + 40 * i, 3 + i)] for i in range(3)]
        self.assertEqual(self.aligned(image, *menu), ["left"] * 3)
        image = screen()
        image[80:140, 80:300] = BLUE
        self.assertEqual(self.aligned(image, [write(image, 150, 100, 4)]), ["center"])

    def test_lines_of_one_text(self):
        image = screen()
        centered = [write(image, 200, 100, 10), write(image, 240, 130, 6)]
        self.assertEqual(self.aligned(image, centered), ["center"])
        image = screen()
        right = [write(image, 200, 100, 10), write(image, 280, 130, 6)]
        self.assertEqual(self.aligned(image, right), ["right"])


class TestFit(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])

    def look(self, **more):
        values = dict(lines=[(100, 100, 200, 120)], size=20.0, color=WHITE, background=GREY, align="left",
                      room=(20, 80, 500, 160))
        return looks.Look(**{**values, **more})

    def test_uses_the_original_size_when_there_is_space(self):
        item = blend.fit("Settings", self.look(), 1.0, QFont())
        self.assertEqual(item.font_px, 20)
        self.assertEqual(item.rect.left(), 100)
        self.assertTrue(item.fits)

    def test_scaled_displays(self):
        self.assertEqual(blend.fit("Settings", self.look(), 0.5, QFont()).font_px, blend.SMALLEST)
        self.assertEqual(blend.fit("Settings", self.look(size=30.0), 0.5, QFont()).font_px, 15)

    def test_long_text_shrinks_but_stays_readable_and_gets_a_background(self):
        item = blend.fit("A very long translation " * 20, self.look(room=(100, 100, 200, 120)), 1.0, QFont())
        self.assertFalse(item.fits)
        self.assertGreaterEqual(item.font_px, blend.SMALLEST)

    def test_does_not_run_into_other_text(self):
        first, second = self.look(), self.look(lines=[(260, 100, 360, 120)], room=(210, 80, 500, 160))
        blocks = [TranslatedBlock("字", "A rather long translation", 0, 0, 1, 1, x) for x in (first, second)]
        a, b = blend.arrange(blocks, 1.0, QFont(), QRectF(0, 0, WIDTH, HEIGHT))
        self.assertFalse(a.rect.intersects(QRectF(260, 100, 100, 20)))
        self.assertFalse(a.rect.intersects(b.rect))


class TestOnScreen(unittest.TestCase):
    """The worker and the overlay together, with a pretend screenshot and OCR."""

    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        for name, value in (("translate_style", "blend"), ("translate_area", "1"), ("translate_display", "inplace"),
                            ("font_family", "")):
            patch = mock.patch.object(config, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.paragraphs = [paragraph([(100, 100, 6)])]
        ocr = SimpleNamespace(ocr_lock=threading.Lock(),
                              ocr_backend=SimpleNamespace(scan=lambda image: self.paragraphs))
        self.worker = TranslateWorker(SimpleNamespace(running=False), ocr)
        self.worker._translate = lambda texts: ["Hello there"] * len(texts)
        self.shown = []
        self.worker.signals.result.connect(lambda area, blocks: self.shown.append(blocks))
        self.area = {"left": 0, "top": 0, "width": WIDTH, "height": HEIGHT}

    def scan(self, image):
        raw = np.dstack([image[..., ::-1], np.zeros((HEIGHT, WIDTH), np.uint8)]).tobytes()
        shot = SimpleNamespace(raw=raw, bgra=raw, size=(WIDTH, HEIGHT), width=WIDTH, height=HEIGHT)
        with mock.patch.object(worker_module.mss, "mss") as mss, \
                mock.patch.object(worker_module, "SETTLE", 0):
            mss.return_value.__enter__.return_value.grab.return_value = shot
            self.worker._tick(self.area)

    def test_blend_in_is_the_default(self):
        self.assertEqual(Config._SCHEMA["Translate"]["translate_style"], "blend")

    def test_nothing_is_redrawn_while_the_text_only_wobbles(self):
        image = screen()
        write(image, 100, 100, 6)
        self.scan(image)
        self.scan(image)
        self.assertEqual(len(self.shown), 1)
        for i in range(1, 5):
            self.paragraphs = [paragraph([(100 + i % 2, 100 - i % 2, 6)])]
            other = image.copy()
            other[250:260, 10 * i:10 * i + 10] = WHITE  # something moves elsewhere
            self.scan(other)
        self.assertEqual(len(self.shown), 1)

    def test_follows_a_new_background_and_scrolling(self):
        image = screen()
        write(image, 100, 100, 6)
        self.scan(image)
        self.scan(image)
        highlighted = screen(BLUE)
        write(highlighted, 100, 100, 6)
        self.scan(highlighted)
        self.scan(highlighted)
        self.assertEqual(self.shown[-1][0].look.background, BLUE)
        scrolled = screen(BLUE)
        write(scrolled, 100, 90, 6)
        self.paragraphs = [paragraph([(100, 90, 6)])]
        self.scan(scrolled)
        self.scan(scrolled)
        self.assertEqual(self.shown[2], [])  # gone from the old place first
        self.assertLess(abs(self.shown[-1][0].look.box[1] - 90), 4)

    def test_solid_box_and_panel_skip_the_extra_work(self):
        image = screen()
        for style, area, display in (("solid", "1", "inplace"), ("blend", "region", "box")):
            config.translate_style, config.translate_area, config.translate_display = style, area, display
            self.worker.reset()
            self.scan(image)
            self.scan(image)
            self.assertIsNone(self.shown[-1][0].look)

    def paint(self, image, blocks):
        overlay = InPlaceOverlay()
        self.addCleanup(overlay.deleteLater)
        overlay.show_blocks(self.area, blocks)
        overlay.hide()
        overlay.resize(WIDTH, HEIGHT)
        picture = QImage(image.tobytes(), WIDTH, HEIGHT, WIDTH * 3, QImage.Format.Format_RGB888) \
            .convertToFormat(QImage.Format.Format_RGB32)
        painter = QPainter(picture)
        overlay.render(painter, flags=overlay.RenderFlag.DrawChildren)
        painter.end()
        data = np.frombuffer(picture.constBits().asstring(WIDTH * HEIGHT * 4), np.uint8)
        return data.reshape(HEIGHT, WIDTH, 4)[..., 2::-1]

    def test_overlay_covers_only_the_original_text(self):
        image = screen()
        x0, y0, x1, y1 = write(image, 100, 100, 6, color=(255, 0, 0))
        found = read(image, (x0, y0, x1, y1))
        found.color, found.align = (0, 255, 0), "left"
        after = self.paint(image, [TranslatedBlock("字", "Hi", 0.1, 0.1, 0.1, 0.1, found)])
        red = (after[..., 0] > 150) & (after[..., 1] < 100)
        self.assertFalse(red.any(), "part of the original is still visible")
        changed = (after != screen()).any(axis=2)
        self.assertTrue(changed.any(), "the translation is missing")
        ys, xs = np.where(changed)
        self.assertTrue(xs.min() >= x0 - 4 and xs.max() <= x1 + 4 and ys.min() >= y0 - 8 and ys.max() <= y1 + 8)

    def test_overlay_still_shows_errors(self):
        after = self.paint(screen(), [TranslatedBlock("字", "⚠ No internet", 0.1, 0.1, 0.1, 0.1)])
        self.assertTrue((after != screen()).any())


class TestLastCharacter(unittest.TestCase):
    """スタート！ is centered with its wide exclamation mark, also when the OCR missed that one."""

    def right(self, color=(255, 170, 10), outline=(0, 0, 0)):
        image = np.full((160, 500, 3), 150, np.uint8)

        def bar(x, wide, color, outline):
            image[46:104, x - 4:x + wide + 4] = outline
            image[50:100, x:x + wide] = color
        for x in range(100, 300, 24):
            bar(x, 12, (255, 170, 10), (0, 0, 0))
        bar(325, 8, color, outline)
        return looks.read_look(image, [(98, 48, 284, 102)], 52.0, False).ink[2]

    def test_it_belongs_to_the_text(self):
        self.assertEqual(self.right(), 333)

    def test_something_else_beside_it_does_not(self):
        self.assertLess(self.right(color=(60, 200, 80)), 310)
        self.assertLess(self.right(outline=(150, 150, 150)), 310)


class TestRowsOfAList(unittest.TestCase):
    """Long rows fill their boxes from one end to the other, but they all begin at the same edge."""

    def rows(self, *ends):
        found = [looks.Look([(622, 221 + 94 * i, end, 255 + 94 * i)], 33.5, (0, 0, 0), (230, 200, 160), room=(621, 207 + 94 * i, 1873, 281 + 94 * i))
                 for i, end in enumerate(ends)]
        for look in found:
            look.patch = np.zeros((1, 1, 3), np.uint8)
        looks.set_alignment(found, 1920)
        return [look.align for look in found]

    def test_all_of_them_begin_at_the_left(self):
        self.assertEqual(set(self.rows(1839, 1837, 1804, 1819, 1830, 1235, 1822, 1844, 1844)), {"left"})
        self.assertEqual(set(self.rows(1844, 1846)), {"left"})


class TestSwappedDots(unittest.TestCase):
    def test_a_row_with_dots_in_the_wrong_order_is_one_line(self):
        def word(x, y, w, h):
            return Word("x", "", BoundingBox((x + w / 2) / 1000, (y + h / 2) / 100, w / 1000, h / 100))
        words = [word(100 + 30 * i, 20, 28, 30) for i in range(8)] + [word(346, 45, 5, 5), word(343, 45, 5, 5)]
        lines, _, _ = looks.text_lines(Paragraph("", words, BoundingBox(0.2, 0.4, 0.3, 0.3), False), 1000, 100)
        self.assertEqual(len(lines), 1)
        words = [word(100 + 30 * i, 20, 28, 30) for i in range(8)] + [word(100, 55, 28, 30)]
        self.assertEqual(len(looks.text_lines(Paragraph("", words, BoundingBox(0.2, 0.4, 0.3, 0.3), False), 1000, 100)[0]), 2)


class TestBar(unittest.TestCase):
    """A hint in a light bar that is hardly taller than the text, over a moving picture."""

    def look(self, bar=(60, 740)):
        image = np.random.default_rng(1).integers(60, 160, (200, 800, 3)).astype(np.uint8) // np.array([1, 2, 5], np.uint8)
        image[82:120, bar[0]:bar[1]] = (217, 204, 186)
        for x in range(150, 640, 9):
            image[86:114, x:x + 3] = 0
        return looks.read_look(image, [(148, 85, 640, 116)], 30.0, False)

    def test_it_takes_the_color_of_the_bar(self):
        look = self.look()
        self.assertIsNone(look.patch)
        self.assertLess(max(abs(a - b) for a, b in zip(look.background, (217, 204, 186))), 6)
        self.assertEqual(look.color, (0, 0, 0))
        self.assertTrue(all(b >= 80 and d <= 122 for _, b, _, d in look.covers), look.covers)  # and stays inside it

    def test_a_box_that_ends_with_the_text_is_no_bar(self):
        self.assertIsNotNone(self.look((147, 641)).patch)


class TestButtonRoom(unittest.TestCase):
    def test_all_of_the_button_but_not_its_border(self):
        image = np.full((120, 300, 3), 230, np.uint8)
        image[40:78, 60:240] = 40
        for y in range(42, 76):
            image[y, 62:238] = (240, 150 + y, 40)
        room = looks._within_the_button((95, 30, 205, 90), image, (100, 47, 200, 71), 24.0)
        self.assertEqual((room[1], room[3]), (42, 76))
        self.assertTrue(62 < room[0] <= 68 and 232 <= room[2] < 238, room)


class TestTitles(unittest.TestCase):
    def test_a_large_word_in_front_of_the_picture_stays_in_one_line(self):
        look = looks.Look([(600, 300, 660, 350)], 50.0, (255, 180, 10), (90, 90, 90), outline=(0, 0, 0), ink=(602, 302, 658, 348),
                          room=(598, 298, 662, 352), align="center", patch=np.zeros((4, 4, 4), np.uint8))
        item = blend.fit("Get ready!", look, 1.0, QFont("Segoe UI"), (), 0, "준비")
        self.assertTrue(item.fits)
        self.assertLess(item.rect.height(), 80)  # one line
        self.assertAlmostEqual(item.rect.center().x(), 630, delta=4)


class TestOutlined(unittest.TestCase):
    def test_a_light_label_with_a_dark_edge_on_a_dark_panel_is_no_button(self):
        """The dark edge isn't the letters, even where the panel behind it is nearly as dark."""
        image = np.zeros((120, 400, 3), np.uint8)
        image[:] = np.linspace(20, 60, 120)[:, None, None]
        for width, color in ((8, (20, 20, 34)), (4, (255, 247, 220))):
            for x in range(100, 280, 30):
                y = 50 + (x // 30) % 3 * 7
                cv2.line(image, (x, y), (x + 22, y), color, width)
                cv2.line(image, (x + 12, 46), (x + 4, 72), color, width)
        look = looks.read_look(image, [(97, 42, 279, 77)], 34.0, False)
        self.assertGreater(min(look.color), 200)
        self.assertLessEqual(look.ink[2] - look.ink[0], 184)


class TestRows(unittest.TestCase):
    def labels(self, left):
        patch = np.zeros((4, 4, 4), np.uint8)
        return [looks.Look([(x, 900, x + 60, 924)], 24.0, (255, 255, 255), (90, 90, 90), room=(x - left, 880, x + 160, 940), patch=patch)
                for x in (400, 700, 1000, 1300)]

    def test_labels_below_their_pictures_are_centered(self):
        row = self.labels(100)
        looks.set_alignment(row, 1920)
        self.assertEqual({look.align for look in row}, {"center"})

    def test_labels_right_beside_their_icons_are_not(self):
        row = self.labels(2)
        looks.set_alignment(row, 1920)
        self.assertEqual({look.align for look in row}, {"left"})


class TestSameColorBehind(unittest.TestCase):
    def test_letters_and_their_outline_lie_around_each_other(self):
        """셋! in front of sand: the sand was taken for the letters, and it stays when the word goes."""
        wall, black, yellow, sand = range(4)
        labels = np.full((60, 120), wall, np.uint8)
        labels[35:48] = sand
        for x in (20, 50, 80):
            labels[8:52, x:x + 16] = black
            labels[12:48, x + 4:x + 12] = yellow
        inside = np.zeros(labels.shape, bool)
        inside[6:54, 16:100] = True

        def pair(a, b):
            return looks._enclosed(labels, a, b, inside) + looks._enclosed(labels, b, a, inside)
        self.assertGreater(pair(yellow, black), 1.1)
        self.assertLess(pair(sand, black), 0.6 * pair(yellow, black))


class TestShadow(unittest.TestCase):
    def test_the_cover_keeps_its_shape_when_a_shadow_falls_on_it(self):
        def picture(shadow):
            image = np.full((120, 400, 3), 250, np.uint8)
            if shadow:
                image[:] = np.linspace(200, 250, 120)[:, None, None]
            for x in range(100, 280, 30):
                y = 50 + (x // 30) % 3 * 7
                cv2.line(image, (x, y), (x + 22, y), (20, 20, 20), 2)
                cv2.line(image, (x + 12, 46), (x + 4, 72), (20, 20, 20), 2)
            return image
        before, after = (looks.read_look(picture(shadow), [(99, 45, 276, 74)], 27.0, False) for shadow in (False, True))
        self.assertIsNone(before.patch)
        self.assertIsNotNone(after.patch)
        shaded = looks.with_background(before, after)
        x, y = shaded.patch_at
        rows, columns = np.nonzero(shaded.patch[..., 3])
        (a, b, c, d), = before.covers
        self.assertEqual((columns.min() + x, rows.min() + y, columns.max() + x + 1, rows.max() + y + 1), (a, b, c, d))
        again = looks.with_background(shaded, after)  # and it stays like that
        self.assertTrue(again is shaded or np.array_equal(again.patch[..., 3], shaded.patch[..., 3]))


class TestShapesBehindALabel(unittest.TestCase):
    """The menus of a game: dark letters over large light and dark shapes."""

    def picture(self, shape):
        image = np.full((120, 400, 3), 64, np.uint8)
        cv2.fillPoly(image, [np.array(shape)], (215, 215, 215))
        for x in range(100, 280, 30):  # six characters of 24 pixels, the last one ends at 274
            cv2.line(image, (x, 50), (x + 24, 50), (0, 0, 0), 3)
            cv2.line(image, (x + 12, 46), (x + 4, 72), (0, 0, 0), 3)
            cv2.line(image, (x + 12, 58), (x + 24, 72), (0, 0, 0), 3)
        return image

    def shown(self, image, look):
        """The picture with only the cover of the label."""
        out = image.copy()
        if look.patch is None:
            for a, b, c, d in look.covers:
                out[b:d, a:c] = look.background
            return out
        x, y = look.patch_at
        part = out[y:y + look.patch.shape[0], x:x + look.patch.shape[1]]
        alpha = look.patch[..., 3:] / 255
        part[:] = part * (1 - alpha) + look.patch[..., :3] * alpha
        return out

    def test_a_corner_of_a_shape_is_not_cut_off(self):
        image = self.picture([(230, 90), (256, 60), (285, 90)])
        look = looks.read_look(image, [(99, 45, 276, 74)], 27.0, False)
        self.assertIsNotNone(look.patch)
        self.assertGreater(int(self.shown(image, look)[74:78, 250:262].mean()), 120)  # the light shape goes on there

    def test_a_shape_at_one_end_is_no_button(self):
        image = self.picture([(0, 0), (90, 0), (150, 120), (0, 120)])
        out = self.shown(image, looks.read_look(image, [(99, 45, 276, 74)], 27.0, False))
        self.assertGreater(int(out[48:72, 101:104].mean()), 150)
        self.assertLess(int(out[48:72, 180:250].mean()), 90)

    def test_the_box_ends_within_the_last_letter(self):
        image = self.picture([(262, 90), (272, 66), (300, 90)])
        for end in (276, 262, 246):  # as it should be, within the letter, and without it
            look = looks.read_look(image, [(99, 45, end, 74)], 27.0, False)
            self.assertGreaterEqual(look.box[2], 273, end)
            self.assertGreater(int(self.shown(image, look)[48:60, 252:274].min()), 25, end)  # nothing dark is left


class TestRoom(unittest.TestCase):
    def test_a_label_diagonally_above_does_not_push_a_centered_one_aside(self):
        room, box = QRectF(546, 546, 344, 78), QRectF(686, 593, 63, 30)
        kept = blend._keep_clear(QRectF(room), box, [QRectF(456, 519, 227, 42)])
        self.assertEqual((kept.left(), kept.right()), (room.left(), room.right()))
        self.assertGreaterEqual(kept.top(), 561)

    def test_text_beside_it_still_limits_the_room(self):
        room, box = QRectF(100, 100, 400, 60), QRectF(100, 110, 80, 30)
        self.assertLess(blend._keep_clear(QRectF(room), box, [QRectF(300, 105, 90, 30)]).right(), 300)


if __name__ == "__main__":
    unittest.main()
