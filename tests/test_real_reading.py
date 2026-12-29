"""The judge of the test games looks at finished pictures like a person does. Here it gets small drawn pictures with known faults, and
a pretend reader that says where the words are. It must find each fault, and nothing in a good picture."""
import tests  # first: a temporary settings folder, and hands off the mouse

import unittest
from unittest import mock

import cv2
import numpy as np

from tests.real import reading
from tests.real.reading import Block, Meanings, Official, Word, anchors, blocks, labels, look

BACK = (200, 210, 215)
TEXTS = {"新しいレースを設定": ["Setup New Race"], "レースをやり直す": ["Restart Race"], "設定": ["Options"], "単人": ["Singleplayer"],
         "多人": ["Multiplayer"], "音量": ["Volume"], "活性化": ["Enabled"]}


def official(texts=None):
    o = Official.__new__(Official)
    o.english, o.forms = dict(texts or TEXTS), []
    o.texts = sorted(o.english, key=len)
    return o


def put(picture, x, y, n, color=(20, 20, 20), size=20):
    """`n` made-up letters of thin strokes. Returns their rects."""
    rects = []
    for i in range(n):
        a = x + i * (size + 4)
        for k in range(0, size, 6):
            cv2.line(picture, (a, y + k), (a + size - 1, y + k), color, 2)
        cv2.line(picture, (a + size // 2, y), (a + size // 2, y + size - 1), color, 2)
        rects.append((a, y, a + size, y + size))
    return rects


class Scene:
    """A game with labels, and translations over it."""

    def __init__(self):
        self.game = np.full((300, 700, 3), BACK, np.uint8)
        self.drawn = np.zeros((300, 700, 4), np.uint8)
        self.words_of_game, self.words_seen = [], []

    def label(self, text, x, y):
        self.words_of_game.append([Word(c, r) for c, r in zip(text, put(self.game, x, y, len(text)))])
        return self

    def translate(self, words, rect, at=None, cover=True, color=(20, 20, 20)):
        x0, y0, x1, y1 = rect
        if cover:
            self.drawn[y0 - 4:y1 + 4, x0 - 4:x1 + 4] = (*BACK, 255)
        if words:
            x, y = at or (x0, y0)
            rects = put(layer := self.drawn[..., :3].copy(), x, y, len(words), color)
            touched = np.any(layer != self.drawn[..., :3], axis=2)
            self.drawn[touched] = np.dstack([layer, np.full(layer.shape[:2], 255, np.uint8)])[touched]
            self.words_seen.append([Word(words, reading.around(rects))])
        return self

    def look(self, meanings=None):
        whole_pictures = iter([self.words_of_game, self.words_seen])  # look() reads the game first, then the finished picture

        def words_in(reader, picture):
            return next(whole_pictures) if picture.shape == self.game.shape else []  # else a closer look at one place
        with mock.patch.object(reading, "words_in", words_in):
            return {s.block.meaning or s.block.text: [k for k, _ in s.wrong] for s in look(None, official(), self.game, self.drawn, meanings=meanings)}


class TestOnePicture(unittest.TestCase):
    def test_a_good_one(self):
        found = Scene().label("音量", 100, 100).translate("Vo", (100, 100, 144, 120)).look()
        self.assertEqual(found, {"音量": []})

    def test_a_cover_without_words(self):
        self.assertIn("empty cover", Scene().label("音量", 100, 100).translate("", (100, 100, 144, 120)).look()["音量"])

    def test_words_beside_their_place(self):
        found = Scene().label("音量", 300, 100).translate("Vo", (300, 100, 344, 120), at=(270, 100)).look()
        self.assertIn("away from its text", found["音量"])

    def test_words_far_from_their_place(self):
        found = Scene().label("音量", 300, 100).translate("Volume", (300, 100, 344, 120), at=(100, 100)).look()
        self.assertIn("empty cover", found["音量"])
        self.assertIn(["words without a text"], found.values())

    def test_letters_that_the_cover_missed(self):
        found = Scene().label("レースをやり直す", 100, 100).translate("RestartR", (100, 100, 250, 120)).look()
        self.assertIn("letters left over", found["レースをやり直す"])

    def test_letters_of_another_color(self):
        found = Scene().label("音量", 100, 100).translate("Vo", (100, 100, 144, 120), color=(255, 255, 255)).look()
        self.assertIn("another color", found["音量"])

    def test_words_where_the_game_has_none(self):
        found = Scene().label("音量", 100, 100).translate("Vo", (100, 100, 144, 120)).translate("Start", (400, 200, 510, 220)).look()
        self.assertEqual(found["音量"], [])
        self.assertIn(["words without a text"], found.values())

    def test_not_translated_yet_is_not_a_wrong_picture(self):
        self.assertEqual(Scene().label("音量", 100, 100).look(), {"音量": []})


class TestTexts(unittest.TestCase):
    def words(self, text, x, y=100, step=24):
        return [Word(c, (x + i * step, y, x + i * step + 20, y + 20)) for i, c in enumerate(text)]

    def test_two_labels_that_were_read_as_one(self):
        line = self.words("新しいレースを設定", 100) + self.words("レースをやり直す", 340)
        self.assertEqual([b.meaning for b in blocks([line], official())], ["新しいレースを設定", "レースをやり直す"])

    def test_a_label_on_two_lines_beside_another_one(self):
        found = blocks([self.words("新しいレースを設", 100) + self.words("レースをやり直す", 330), self.words("定", 184, 128)], official())
        self.assertEqual({b.meaning: len(b.rects) for b in found}, {"新しいレースを設定": 2, "レースをやり直す": 1})

    def test_one_sentence_in_two_pieces(self):
        found = blocks([self.words("新しい", 100), self.words("レースを設定", 180)], official())
        self.assertEqual([b.meaning for b in found], ["新しいレースを設定"])

    def test_labels_side_by_side(self):
        seen = labels([[Word("New", (100, 100, 140, 120)), Word("Race", (146, 100, 190, 120)), Word("Restart", (240, 100, 300, 120))]])
        self.assertEqual([n.text for n in seen], ["New Race", "Restart"])

    def test_which_side_a_text_is_lined_up_with(self):
        def row(text, x0, x1, y):
            return Block([[Word(text, (x0, y, x1, y + 26))]])
        right = [row("a", 740, 823, 100), row("b", 770, 823, 160), row("c", 740, 823, 220), row("d", 770, 823, 280)]
        self.assertEqual([anchors(b, right) for b in right], [{"right"}] * 4)
        middle = [row("a", 100, 200, 100), row("b", 120, 180, 160), row("c", 80, 220, 220)]
        self.assertEqual([anchors(b, middle) for b in middle], [{"middle"}] * 3)


class TestMeanings(unittest.TestCase):
    def setUp(self):
        self.meanings = Meanings.__new__(Meanings)
        self.meanings.official = official()
        self.meanings.graded = {"多人": {"right": ["Multiplayer"]}, "単人": {"right": ["Single Player"]}, "設定": {"poor": ["Set"]}}

    def test_the_translation_of_another_text_is_wrong(self):
        self.assertEqual(self.meanings.grade("多人", "Multiplayer")[0], "right")
        self.assertEqual(self.meanings.grade("多人", "Single Player")[0], "wrong")
        self.assertEqual(self.meanings.grade("単人", "Multiplayer")[0], "wrong")

    def test_the_games_own_english_is_right_and_the_rest_needs_a_person(self):
        self.assertEqual(self.meanings.grade("音量", "Volume")[0], "right")
        self.assertEqual(self.meanings.grade("設定", "Set")[0], "poor")
        self.assertEqual(self.meanings.grade("音量", "Loudspeaker")[0], "unknown")

    def test_the_list_of_checked_translations(self):
        """What a person decided about the translations of the real rounds."""
        for language, text, english, grade in (("zh_CN", "多人游戏", "Single Player", "wrong"), ("zh_CN", "多人游戏", "Multiplayer", "right"),
                                               ("ja", "レースをやり直す", "new race", "wrong"), ("ja", "レースをやり直す", "Restart race", "right"),
                                               ("ko", "이름", "This", "wrong")):
            with self.subTest(text=text, english=english):
                self.assertEqual(Meanings(language, official({}), ).grade(text, english)[0], grade)


if __name__ == "__main__":
    unittest.main()
