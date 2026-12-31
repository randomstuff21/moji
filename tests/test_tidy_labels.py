"""What makes a translated menu look like the original one: sharp pictures around the letters, one style in a row, nothing left over."""
import tests  # first: a temporary settings folder, and no real mouse
import itertools
import unittest
from dataclasses import replace
from types import SimpleNamespace

import cv2
import numpy as np
from PyQt6.QtCore import QRectF
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import QApplication

from meikipop.gui import blend
from meikipop.ocr.interface import BoundingBox, Paragraph, Word
from meikipop.ocr.providers.postprocessing import join_rows
from meikipop.translate import look as looks


def checkered():
    image = np.full((140, 460, 3), 60, np.uint8)
    for x in range(0, 460, 50):
        cv2.fillPoly(image, [np.array([(x, 0), (x + 25, 0), (x + 55, 140), (x + 30, 140)])], (200, 200, 200))
    return image


def write(image, count, x=100, color=(255, 165, 0), y=47):
    image = image[y - 47:]
    for i in range(count):
        a = x + 30 * i
        cv2.line(image, (a, 52), (a + 24, 52), color, 3)
        cv2.line(image, (a + 12, 48), (a + 4, 74), color, 3)
        cv2.line(image, (a + 12, 60), (a + 24, 74), color, 3)
    return x, y, x + 30 * count - 4, y + 29


def shown(image, look):
    out = image.astype(float)
    x, y = look.patch_at
    h, w = look.patch.shape[:2]
    alpha = look.patch[..., 3:] / 255
    out[y:y + h, x:x + w] = out[y:y + h, x:x + w] * (1 - alpha) + look.patch[..., :3] * alpha
    return out


def label(x, color=(0, 1, 0), measured=(0, 1, 0), slant=0.0, bold=False, size=22.0, width=100, y=560):
    return looks.Look([(x, y, x + width, y + 22)], size, color, (90, 90, 90), ink=(x, y, x + width, y + 22),
                      measured=measured, slant=slant, bold=bold)


class TestCovers(unittest.TestCase):
    def test_the_picture_between_the_letters_stays_sharp(self):
        clean, image = checkered(), checkered()
        box = write(image, 6)
        look = looks.read_look(image, [box], 28.0)
        self.assertIsNotNone(look.patch)
        away = np.abs(shown(image, look) - clean).max(axis=2)[box[1] - 8:box[3] + 8, box[0] - 8:box[2] + 8]
        self.assertLess((away > 40).mean(), 0.15)  # only where a letter lay on an edge the guess may be wrong

    def test_a_full_stop_that_the_ocr_left_out_is_covered(self):
        image = np.full((140, 460, 3), (240, 200, 150), np.uint8)
        image[:, 200:] = (215, 180, 140)
        image[:, 300:] = (240, 200, 150)
        box = write(image, 6, color=(0, 0, 0))
        cv2.circle(image, (box[2] + 14, 72), 3, (0, 0, 0), -1)
        look = looks.read_look(image, [box], 28.0)
        self.assertIsNotNone(look.patch)
        self.assertGreater(shown(image, look)[66:78, box[2] + 8:box[2] + 21].min(), 100)


class TestBarWithADarkEdge(unittest.TestCase):
    def test_the_cover_ends_where_the_bar_does_wherever_the_ocr_puts_the_box(self):
        rng = np.random.default_rng(2)
        image = np.clip(rng.normal((180, 125, 40), 12, (130, 520, 3)), 0, 255).astype(np.uint8)
        image[42:84, 40:480] = (20, 18, 12)  # the edge
        image[45:81, 43:477] = (217, 206, 184)
        a, b, c, d = write(image, 9, color=(5, 0, 0))
        for shift in (-2, 0, 2):
            look = looks.read_look(image, [(a, b + shift, c, d + shift)], 30.0)
            self.assertIsNone(look.patch)
            self.assertEqual((look.covers[0][1], look.covers[0][3]), (45, 81))
            self.assertGreater(np.count_nonzero(look.letters), 800)  # that is how Moji knows whether the text is still there


class TestShadedButton(unittest.TestCase):
    def test_the_tops_of_the_letters_are_not_cut_off(self):
        image = np.full((120, 420, 3), 200, np.uint8)
        for y in range(38, 90):  # lighter toward its edges
            image[y, 30:390] = 125 + round(1.6 * abs(y - 64))
        a, b, c, d = write(image, 3, x=160, color=(0, 0, 0))
        look = looks.read_look(image, [(a, b, c, d)], 33.0)
        self.assertLessEqual(look.lines[0][1], b)
        left = shown(image, look)[b - 2:d + 2, a:c].min()
        self.assertGreater(left, 90)


class TestNewLight(unittest.TestCase):
    def test_the_letters_themselves_are_no_new_light(self):
        """Large orange letters fill most of the cover of a title."""
        rng = np.random.default_rng(3)
        image = np.clip(rng.normal(40, 9, (130, 420, 3)), 0, 255).astype(np.uint8)
        image[60:, 200:] += 60
        line = write(image, 9)
        look = looks.read_look(image, [line], 40.0)
        self.assertIsNotNone(look.patch)
        screen = np.dstack([image[..., ::-1], np.full(image.shape[:2], 255, np.uint8)])
        self.assertIs(looks.in_this_light(screen, look), look)
        lighter = screen.copy()
        lighter[..., :3] += 16
        new = looks.in_this_light(lighter, look)
        self.assertAlmostEqual(float(new.patch[..., :3].mean() - look.patch[..., :3].mean()), 16, delta=4)


class TestTitleThatFades(unittest.TestCase):
    def draw(self, ground):
        """Bold letters from yellow to orange with a thin black edge, as in the title of a menu."""
        image, shape = ground.copy(), np.zeros((160, 420), np.uint8)
        for x in (120, 200):
            for a, b in (((x, 60), (x + 50, 60)), ((x + 25, 45), (x + 25, 110)), ((x, 85), (x + 50, 85)), ((x + 5, 108), (x + 48, 108))):
                cv2.line(shape, a, b, 255, 11)
        image[cv2.dilate(shape, np.ones((7, 7), np.uint8)) > 0] = (12, 5, 4)
        down = np.clip((np.arange(160) - 45) / 65, 0, 1)[:, None, None]
        letters = np.array((250, 205, 25)) * (1 - down) + np.array((245, 135, 0)) * down
        image[shape > 0] = np.broadcast_to(letters, image.shape)[shape > 0]
        return cv2.GaussianBlur(image, (3, 3), 0)

    def test_it_keeps_its_color_wherever_the_box_is(self):
        rng = np.random.default_rng(2)
        light = np.clip(rng.normal(210, 4, (160, 420, 1)) + np.linspace(-15, 15, 160)[:, None, None], 0, 255).repeat(3, 2).astype(np.uint8)
        split = light.copy()
        split[:, :215] = np.clip(rng.normal(42, 4, (160, 215, 3)), 0, 255)
        for name, ground in (("light", light), ("half dark", split)):
            image = self.draw(ground)
            for dx, dy, dw, dh in itertools.product((-5, 0), (-4, 0, 3), (0, 5), (-3, 2)):
                box = (113 + dx, 50 + dy, 257 + dw, 116 + dh)
                look = looks.read_look(image, [box], 66.0)
                self.assertGreater(look.color[0] - look.color[2], 150, (name, box, look.color))
                self.assertIsNotNone(look.outline, (name, box))
                self.assertLess(max(look.outline), 60, (name, box))


class TestTextInAButton(unittest.TestCase):
    def test_the_text_stays_on_one_line_on_a_scaled_screen(self):
        """At 150% scaling, letters as small as those of the button are below the usual limit. A second line would hang out of it."""
        self.app = QApplication.instance() or QApplication([])
        image = np.full((120, 300, 3), 215, np.uint8)
        image[40:72, 80:204] = (20, 15, 10)
        image[42:70, 82:202] = np.linspace((250, 190, 70), (220, 130, 25), 28)[:, None].astype(np.uint8)
        for x in range(96, 180, 22):
            cv2.line(image, (x, 47), (x + 14, 47), (0, 0, 0), 2)
            cv2.line(image, (x + 7, 47), (x + 7, 65), (0, 0, 0), 2)
            cv2.line(image, (x, 57), (x + 14, 57), (0, 0, 0), 2)
        look = looks.read_look(image, [(95, 45, 178, 66)], 21.0)
        looks.set_alignment([look], 300)
        block = SimpleNamespace(original="性能测试", translated="New Game", look=look, font_px=0, spot=None, caption=False)
        item, = blend.arrange([block], 1 / 1.5, QFont("Segoe UI"), QRectF(0, 0, 200, 80))
        self.assertTrue(item.fits, (item.font_px, look.room, look.ink, look.size, item.rect))
        self.assertGreaterEqual(item.rect.top() * 1.5, 38)
        self.assertLessEqual(item.rect.bottom() * 1.5, 74)

    def test_the_edge_of_a_field_does_not_run_down_into_the_gaps(self):
        """Letters right below a grey or black line. What was behind them is the light field, not that line."""
        for line in ((25, 20, 15), (125, 115, 110)):
            image = np.full((90, 400, 3), 230, np.uint8)
            image[18:21] = line
            letters = np.zeros((90, 400), np.uint8)
            for x in range(60, 330, 26):
                cv2.line(letters, (x, 26), (x + 16, 26), 1, 3)
                cv2.line(letters, (x + 8, 23), (x + 8, 44), 1, 3)
            image[letters > 0] = (0, 0, 0)
            cover = np.zeros((90, 400), bool)
            cover[20:48, 55:350] = True
            behind = looks._behind(image, letters > 0, 28)
            guess = looks._keep_the_picture(image, behind, letters > 0, cover, 28, ((0, 0, 0), None))
            self.assertGreater(int(guess[letters > 0].min()), 200, line)
            self.assertTrue((guess[18:21, :50] == image[18:21, :50]).all())


class TestShadowOfAWindow(unittest.TestCase):
    def test_it_is_no_new_light(self):
        image = np.full((120, 420, 3), 255, np.uint8)
        for x in range(100, 330, 26):
            cv2.line(image, (x, 52), (x + 16, 52), (20, 20, 20), 3)
            cv2.line(image, (x + 8, 46), (x + 8, 68), (20, 20, 20), 3)
        look = looks.read_look(image, [(98, 44, 344, 72)], 27.0)
        self.assertIsNone(look.patch)

        def under(shade):
            seen = np.clip(image.astype(int) - shade, 0, 255).astype(np.uint8)
            return looks.in_this_light(np.dstack([seen[..., ::-1], np.full(seen.shape[:2], 255, np.uint8)]), look)
        self.assertIs(under(np.linspace(80, 0, 120).astype(int)[:, None, None]), look)
        self.assertLess(abs(under(30).background[0] - 225), 4)  # but a button that gets darker is one


class TestSandBehindAWord(unittest.TestCase):
    def test_orange_letters_in_front_of_an_orange_road(self):
        """Sand reaches into the box from the side, and the road below has the color of the letters."""
        rng = np.random.default_rng(6)
        image = np.clip(rng.normal((108, 110, 128), 6, (240, 600, 3)), 0, 255).astype(np.uint8)
        image[128:150] = np.clip(rng.normal((229, 220, 164), 6, (22, 600, 3)), 0, 255)
        image[150:] = np.clip(rng.normal((240, 176, 20), 6, (90, 600, 3)), 0, 255)
        for thick, color in ((13, (10, 5, 5)), (6, (250, 178, 10))):
            for x in (230, 300):
                cv2.line(image, (x, 95), (x + 40, 95), color, thick)
                cv2.line(image, (x + 40, 85), (x + 40, 140), color, thick)
                cv2.line(image, (x, 95), (x, 130), color, thick)
        for box in ((222, 80, 346, 146), (222, 86, 338, 142), (226, 80, 330, 140)):
            look = looks.read_look(image, [box], 50.0)
            self.assertLess(max(abs(a - b) for a, b in zip(look.color, (250, 178, 10))), 40, (box, look.color))


class TestShapeBehindAParagraph(unittest.TestCase):
    def test_a_lighter_shape_is_not_a_part_of_the_letters(self):
        rng = np.random.default_rng(4)
        image = np.clip(rng.normal((216, 184, 145), 2, (220, 700, 3)), 0, 255).astype(np.uint8)
        image[52:124, 230:480] = np.clip(rng.normal((234, 208, 166), 2, (72, 250, 3)), 0, 255)  # it ends within the text
        lines = [write(image, 20, color=(8, 2, 0), x=40, y=y) for y in (50, 94)]
        inside = np.zeros(image.shape[:2], bool)
        for a, b, c, d in lines:
            inside[b:d, a:c] = True
        around = ~inside
        around[52:124, 230:480] = False
        color, _, letters = looks._letter_colors(image, inside, around, np.array([216.0, 184.0, 145.0]), False)
        self.assertLess(max(color), 40)
        strokes = (image.max(axis=2) < 60) & inside
        self.assertGreater(letters[strokes].mean(), 0.9)
        self.assertLess(letters[52:79, 230:480][~strokes[52:79, 230:480]].mean(), 0.1)


class TestWhereALabelLinesUp(unittest.TestCase):
    def test_a_short_label_before_its_arrow_ends_where_the_others_do(self):
        first, second = label(890, width=98, size=33.0, y=385), label(925, width=65, size=33.0, y=456)
        first.room, second.room = (690, 340, 1031, 453), (700, 422, 1050, 537)
        looks.set_alignment([first, second], 1920)
        self.assertEqual(second.align, "right")

    def test_a_label_in_a_button_stays_in_the_middle(self):
        above, below = label(218, width=70, size=33.0, y=864), label(218, width=57, size=33.0, y=988)
        above.room, below.room = (126, 838, 382, 934), (125, 958, 382, 1054)
        for look in (above, below):
            look.patch = np.zeros((4, 4, 4), np.uint8)
        looks.set_alignment([above, below], 1920)
        self.assertEqual(below.align, "center")


class TestLaterLabels(unittest.TestCase):
    def test_labels_that_come_later_are_as_bold_as_those_that_are_there(self):
        there = [label(100, bold=True), label(300, bold=True), label(500)]
        for style in (True, False):
            for look in there:
                look.bold = style
            self.assertEqual({r.bold for r in looks.match_styles([label(700, bold=not style), label(900)], there)}, {style})


class TestHintBar(unittest.TestCase):
    def test_a_box_that_reaches_over_the_edge_of_the_bar(self):
        """The hints of a game: a low light bar with a dark edge, and the picture above and below it."""
        rng = np.random.default_rng(1)
        image = cv2.GaussianBlur(rng.integers(60, 200, (140, 460, 3), np.uint8), (0, 0), 6) // 2
        image[44:80] = (80, 65, 45)
        image[46:78] = (215, 205, 184)
        x0, y0, x1, y1 = write(image, 7, color=(5, 0, 0))
        looked = [looks.read_look(image, [box], 28.0) for box in ((x0, y0, x1, y1), (x0, 43, x1, y1), (x0, 44, x1, 81))]
        for look in looked:
            self.assertIsNone(look.patch)  # one even cover, not the letters with a piece of the edge
            self.assertGreaterEqual(look.covers[0][1], 45)
            self.assertLessEqual(look.covers[0][3], 79)


class TestSmallButton(unittest.TestCase):
    def button(self):
        """Orange, darkest in the middle, with a black edge that nearly touches the letters."""
        image = np.full((140, 460, 3), 200, np.uint8)
        image[40:84, 80:300] = (30, 20, 5)
        for y in range(42, 82):
            t = abs(y - 62) / 20
            image[y, 82:298] = (218 + 14 * t, 125 + 65 * t, 25 + 60 * t)
        return image

    def test_it_looks_like_the_button_without_its_text(self):
        clean, image = self.button(), self.button()
        x0, y0, x1, y1 = write(image, 6, color=(6, 1, 0))
        for box in ((x0, y0, x1, y1), (x0, 43, x1, 80)):
            look = looks.read_look(image, [box], 28.0)
            self.assertLess(sum(look.color), 60)  # black letters, and not the orange between them
            away = np.abs(shown(image, look) - clean).max(axis=2)[42:82, 84:296]
            self.assertLess((away > 30).mean(), 0.02)


class TestAnotherLight(unittest.TestCase):
    def test_a_remembered_label_takes_the_shade_of_its_button(self):
        def screen(color):
            image = np.full((140, 460, 3), 90, np.uint8)
            image[30:94, 60:320] = color
            return image, write(image, 6, color=(0, 0, 0))
        dark, box = screen((250, 160, 50))
        light, _ = screen((245, 180, 100))
        bgra = np.dstack([light[..., ::-1], np.full(light.shape[:2], 255, np.uint8)])
        shaped = looks.read_look(dark, [box], 28.0)
        self.assertIsNotNone(shaped.patch)
        plain = replace(shaped, patch=None, background=(250, 160, 50), covers=[(70, 36, 310, 88)])
        for look in (plain, shaped):
            now = looks.in_this_light(bgra, look)
            self.assertLess(looks.color_distance(now.background, (245, 180, 100)), 4)
        self.assertIs(looks.in_this_light(np.dstack([dark[..., ::-1], bgra[..., 3]]), plain), plain)


class TestRowsOfAList(unittest.TestCase):
    def line(self, text, x, y=200, size=22):
        words = [Word(c, "", BoundingBox((x + (i + .5) * size) / 1280, y / 720, size / 1280, size / 720)) for i, c in enumerate(text)]
        w = len(text) * size
        return Paragraph(text, words, BoundingBox((x + w / 2) / 1280, y / 720, w / 1280, size / 720), False)

    def test_a_dot_that_is_too_far_back_starts_no_new_line(self):
        p = self.line("あいうえおかきくけこさしすせそ...", 100)
        for w, x in zip(p.words[-3:], (442, 455, 430)):
            object.__setattr__(w, "box", BoundingBox(x / 1280, 206 / 720, 4 / 1280, 5 / 720))
        lines, size, _ = looks.text_lines(p, 1280, 720)
        self.assertEqual(len(lines), 1)
        self.assertAlmostEqual(size, 22, delta=2)
        first = p.words[-3]
        object.__setattr__(first, "box", BoundingBox(431 / 1280, 212 / 720, 1.2 / 1280, 1.2 / 720))  # and one just below the line
        self.assertEqual(len(looks.text_lines(p, 1280, 720)[0]), 1)

    def test_a_name_and_its_sentence_belong_together(self):
        lines = join_rows([self.line("ジッパー", 418), self.line("使うとカートが急加速します。ご注意ください", 418 + 5 * 22)])
        self.assertEqual([p.full_text for p in lines], ["ジッパー\u3000使うとカートが急加速します。ご注意ください"])

    def test_labels_stay_apart(self):
        for other, x, y in (("設定する", 418 + 5 * 22, 200), ("使うとカートが急加速します。ご注意ください", 418 + 8 * 22, 200),
                            ("使うとカートが急加速します。ご注意ください", 418 + 5 * 22, 230)):
            self.assertEqual(len(join_rows([self.line("ジッパー", 418), self.line(other, x, y)])), 2)


class TestOneStyle(unittest.TestCase):
    def test_a_line_whose_start_was_missed_begins_where_its_letters_do(self):
        rows = [label(418, width=780, y=140 + 60 * i) for i in range(5)]
        rows[2].lines = [(550, 260, 1198, 282)]  # the ink still begins at 418
        looks.set_alignment(rows, 1280)
        self.assertEqual({r.align for r in rows}, {"left"})

    def test_a_row_of_a_list_whose_first_word_was_missed_begins_with_the_others(self):
        rows = [label(418, width=780, y=140 + 60 * i) for i in range(5)]
        rows[2].lines, rows[2].ink, rows[2].room = [(499, 260, 1198, 282)], (499, 260, 1198, 282), (418, 250, 1246, 292)
        looks.set_alignment(rows, 1280)
        self.assertEqual((rows[2].align, rows[2].box[0]), ("left", 418))

    def test_labels_of_a_row_share_color_and_style(self):
        row = [label(100), label(300, color=(255, 255, 255)), label(500, slant=0.1), label(700, color=(255, 255, 255)), label(900, bold=True)]
        result = looks._like_the_row(row)
        self.assertEqual({r.color for r in result}, {(0, 1, 0)})
        self.assertEqual({r.slant for r in result}, {0.0})
        self.assertEqual({r.bold for r in result}, {False})
        self.assertTrue(result[1].glow and result[1].outline)

    def test_a_label_that_really_has_another_color_keeps_it(self):
        red = label(500, color=(250, 40, 30), measured=(250, 40, 30))
        self.assertEqual(looks._like_the_row([label(100), label(300), red, label(700)])[2].color, (250, 40, 30))

    def test_a_long_sentence_does_not_shrink_the_buttons_beside_it(self):
        def block(look):
            return SimpleNamespace(look=look)
        button, other, sentence = block(label(100)), block(label(100, y=650, color=(10, 0, 1), size=21.5)), block(label(418, width=780))
        groups = blend._groups([button, sentence, other])
        self.assertEqual(sorted(len(g) for g in groups), [1, 2])


if __name__ == "__main__":
    unittest.main()
