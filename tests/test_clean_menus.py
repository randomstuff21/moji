"""A game's menus: one reading per label, no translated icons, labels that stay apart, and the letters' real place and slant.
Also what belongs to playing: the preset's model, old models, and the bar's opacity slider."""
import tests  # first: a temporary settings folder, and hands off the mouse

import os
import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest import mock

import numpy as np
from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QColor, QImage, QFont, QFontDatabase, QPainter, QPainterPath, QTransform
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QSlider

from meikipop.config.config import config
from meikipop.gui import blend, presets, translate_overlay
from meikipop.gui.input import InputLoop
from meikipop.ocr.interface import BoundingBox, Paragraph, Word
from meikipop.ocr.providers.postprocessing import group_lines_into_paragraphs, without_icons
from meikipop.translate import look as looks, offline
from meikipop.translate.readings import Readings, alike
from tests.goals.features.fresh import FreshMoji

app = QApplication.instance() or QApplication([])
FONT = os.path.join(os.environ.get("WINDIR", "C:/Windows"), "Fonts", "YuGothM.ttc")
usual_font = app.font()


def setUpModule():
    if "Yu Gothic UI" not in QFontDatabase.families():  # Qt's pretend desktop knows no Windows fonts
        QFontDatabase.addApplicationFont(FONT)


def tearDownModule():
    """The other files were written for the pretend desktop's own font. FreshMoji sets another one too."""
    QFontDatabase.removeAllApplicationFonts()
    app.setFont(usual_font)


def line(text, x, y, letter, block, sure=1.0):
    """A line of text as the OCR gives it. Everything is in pixels of a 1000 x 1000 picture."""
    words = [Word(c, "", BoundingBox((x + (i + .5) * letter) / 1000, y / 1000, letter / 1000, letter / 1000), sure) for i, c in enumerate(text)]
    return Paragraph(text, words, BoundingBox((x + len(text) * letter / 2) / 1000, y / 1000, len(text) * letter / 1000, letter / 1000), False, block)


class TestReadings(unittest.TestCase):
    def settle(self, *texts, sure=1.0):
        readings, result = Readings(), []
        for i, text in enumerate(texts):
            found = readings.settle([line(text, 100, 100, 30, 0, sure)] if text else [], float(i))
            result.append(found[0].full_text if found else None)
        return result

    def test_one_letter_read_differently_keeps_the_usual_reading(self):
        self.assertEqual(self.settle("ドゥームズデイ", "ドゥームズデイ", "ドゥームステイ", "ドゥームズデイ", "ドゥームメディ", "ドゥームズデイ")[1:],
                         ["ドゥームズデイ"] * 5)
        self.assertEqual(self.settle("경기 기록", "경기 기록", "경기 기륵", "경기 기록")[1:], ["경기 기록"] * 3)

    def test_the_reading_that_comes_most_often_wins(self):
        self.assertEqual(self.settle("イベート", "イベント", "イベント", "イベント")[-1], "イベント")

    def test_another_number_or_text_is_shown_at_once(self):
        self.assertEqual(self.settle("残り12日", "残り12日", "残り11日")[-1], "残り11日")
        self.assertEqual(self.settle("保存する", "保存する", "終了")[-1], "終了")
        self.assertFalse(alike("対戦を始", "対戦を始める"))  # being typed

    def test_a_text_that_really_changed_a_little(self):
        self.assertEqual(self.settle(*["設定を変更する"] * 9, *["設定を変更した"] * 4)[-1], "設定を変更した")
        self.assertEqual(self.settle("設定を変更する", "設定を変更する", None, None, "設定を変更した")[-1], "設定を変更した")

    def test_what_is_read_differently_every_time_is_left_alone(self):
        self.assertIsNone(self.settle("アイウエオカ", "アキウエオカ", "アイクエオカ", "アイウケオカ", "アイウエコカ", "アイウエオサ")[-1])

    def test_a_drawing_is_not_a_text(self):
        self.assertEqual(self.settle("丹か", sure=0.7), [None])
        self.assertEqual(self.settle("設定", sure=1.0), ["設定"])
        self.assertEqual(self.settle("図鑑", sure=0.84), ["図鑑"])  # a real word in a glowing menu


class TestLabels(unittest.TestCase):
    def texts(self, *lines):
        return [p.full_text for p in group_lines_into_paragraphs(list(lines))]

    def test_an_icon_is_not_a_part_of_the_label(self):
        for icon, sure in (("★", 1.0), ("・", .95), ("▶", .9), ("4", .87)):
            words = line(icon + "お知らせ", 0, 0, 30, 0).words
            words[0] = replace(words[0], confidence=sure)
            self.assertEqual("".join(w.text for w in without_icons(words, [1])), "お知らせ")
        words = line("3つの扉", 0, 0, 30, 0).words
        self.assertEqual(len(without_icons(words, [4])), 4)

    def test_labels_below_each_other_stay_apart(self):
        self.assertEqual(self.texts(line("竜の祭典", 100, 100, 44, 0), line("残り12日5時間", 100, 160, 22, 1)), ["竜の祭典", "残り12日5時間"])
        self.assertEqual(self.texts(line("仲間を招待", 100, 100, 30, 0), line("任務を確認", 100, 154, 30, 1)), ["仲間を招待", "任務を確認"])

    def test_the_last_character_of_a_sentence_in_a_line_of_its_own(self):
        with mock.patch.object(config, "translate_enabled", True):
            for first, rest in (("바나나를 피하세", "요!"), ("파워업을 줄 것입니", "다."), ("青い箱を集めるといいことがありま", "す。")):
                self.assertEqual(self.texts(line(first, 100, 100, 30, 0), line(rest, 100, 138, 26, 1)), [first + rest])
            self.assertEqual(len(self.texts(line("바나나를 피하세요!", 100, 100, 30, 0), line("네!", 100, 138, 26, 1))), 2)  # it was complete
            self.assertEqual(len(self.texts(line("도전을 완료하기", 100, 100, 30, 0), line("네!", 160, 138, 26, 1))), 2)  # not below its start

    def test_a_wrapped_sentence_stays_whole(self):
        for blocks in ((0, 0), (0, 1)):
            self.assertEqual(len(self.texts(line("この設定を高くすると画面が", 100, 100, 30, blocks[0]),
                                            line("きれいになります", 100, 145, 30, blocks[1]))), 1)
        self.assertEqual(len(self.texts(line("途中で終了", 100, 100, 30, 0), line("すると記録", 100, 145, 30, 0), line("が消えます", 100, 190, 30, 0))), 1)


@unittest.skipUnless(os.path.exists(FONT), "needs a Japanese Windows font")
class TestLetters(unittest.TestCase):
    def picture(self, slant):
        image = QImage(700, 200, QImage.Format.Format_RGB32)
        rough = np.random.default_rng(2).integers(20, 120, (4, 7, 3), np.uint8)
        painter = QPainter(image)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawImage(QRectF(0, 0, 700, 200), QImage(rough.tobytes(), 7, 4, 21, QImage.Format.Format_RGB888))
        path, font = QPainterPath(), QFont("Yu Gothic UI")
        font.setPixelSize(44)
        path.addText(150, 120, font, "対戦の記録")
        path = QTransform(1, 0, -slant, 1, slant * 120, 0).map(path)
        painter.strokePath(path, QColor(0, 0, 0))
        painter.fillPath(path, QColor("white"))
        painter.end()
        pixels = np.frombuffer(image.constBits().asstring(image.sizeInBytes()), np.uint8).reshape(200, 700, 4)[..., 2::-1]
        return np.ascontiguousarray(pixels), path.boundingRect()

    def test_finds_the_letters_and_their_slant(self):
        for slant in (0.0, 0.2):
            with self.subTest(slant=slant):
                pixels, true = self.picture(slant)
                box = tuple(int(v) for v in (true.left() - 5, true.top() - 4, true.right() + 4, true.bottom() + 5))
                look = looks.read_look(pixels, [box], 44)
                for found, real in zip(look.ink, (true.left(), true.top(), true.right(), true.bottom())):
                    self.assertAlmostEqual(found, real, delta=2)
                self.assertAlmostEqual(look.slant, slant, delta=0.06)

    def test_the_translation_is_no_bigger_and_starts_at_the_same_place(self):
        pixels, true = self.picture(0.2)
        look = looks.read_look(pixels, [(int(true.left()), int(true.top()), int(true.right()), int(true.bottom()))], 44)
        for side in ("left", "center", "right"):
            look.align = side
            item = blend.fit("Record", look, 1.0, blend.overlay_font(), original="対戦の記録")
            image = QImage(700, 200, QImage.Format.Format_ARGB32_Premultiplied)
            image.fill(0)
            painter = QPainter(image)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            item.look.outline = None
            blend.paint_text(painter, item, blend.overlay_font())
            painter.end()
            drawn = np.frombuffer(image.constBits().asstring(image.sizeInBytes()), np.uint8).reshape(200, 700, 4)[..., 3] > 90
            columns, rows = np.flatnonzero(drawn.any(axis=0)), np.flatnonzero(drawn.any(axis=1))
            off = {"left": columns[0] - true.left(), "right": columns[-1] + 1 - true.right(),
                   "center": (columns[0] + columns[-1] + 1 - true.left() - true.right()) / 2}[side]
            self.assertLessEqual(abs(off), 3, side)
            self.assertLessEqual(rows[-1] + 1 - rows[0], true.height() + 1)


class TestAnswers(unittest.TestCase):
    def test_a_label_never_becomes_the_whole_menu(self):
        self.assertTrue(offline.repeats_context("ワー", "Play\nPass\nEvent\nHero"))
        self.assertFalse(offline.repeats_context("戦闘開始", "Start Battle"))
        self.assertFalse(offline.repeats_context("対戦の記録を見る", "View Match History"))
        translator = offline.OfflineTranslator()
        with mock.patch.object(translator, "_ask", side_effect=["Play\nPass\nHero", "War"]) as ask:
            self.assertEqual(translator._translate_one("", "ワー", "English", "Play"), "War")
            self.assertEqual(ask.call_count, 2)
        with mock.patch.object(translator, "_ask", return_value="Play\nPass\nHero"):
            self.assertEqual(translator._translate_one("", "ワー", "English", "Play"), "")  # rather the original

    def test_a_locked_screen_has_no_mouse(self):
        with mock.patch.object(InputLoop, "_mouse_controller", SimpleNamespace(position=(40, 50))):
            self.assertEqual(InputLoop.get_mouse_pos(), (40, 50))
        with mock.patch.object(InputLoop, "_mouse_controller", SimpleNamespace(position=None)):
            self.assertEqual(InputLoop.get_mouse_pos(), (40, 50))


class TestModels(FreshMoji):
    def setUp(self):
        super().setUp()
        self.here = {"balanced"}
        for p in (mock.patch.object(offline.OfflineTranslator, "installed", lambda _, level: level in self.here),
                  mock.patch.object(offline, "graphics_memory", return_value=12 * 1024 ** 3)):
            p.start()
            self.addCleanup(p.stop)

    def test_a_game_uses_lightweight_and_shows_go_back_to_balanced(self):
        self.here = {"balanced", "lightweight"}
        config.offline_quality = "balanced"
        self.assertEqual(presets._choose_model(presets.PRESETS["Game"]), "lightweight")
        config.offline_quality = "lightweight"
        for name in ("Subtitles", "Manga", "Reading"):
            self.assertEqual(presets._choose_model(presets.PRESETS[name]), "balanced")
        self.here = {"lightweight"}  # nobody has to download it for that
        self.assertEqual(presets._choose_model(presets.PRESETS["Subtitles"]), "")

    def test_an_earlier_yes_does_not_download_a_second_model(self):
        config.offline_quality, config.offline_download = "lightweight", "yes"
        translator = offline.OfflineTranslator()
        translator._loaded = "balanced"
        with mock.patch.object(offline.OfflineTranslator, "_running", return_value=True), \
                mock.patch.object(offline.OfflineTranslator, "_start_download") as start:
            translator.status()
            start.assert_not_called()
            translator._agreed = "lightweight"
            translator.status()
            start.assert_called_once()

    def switch(self, answer):
        self.here = {"balanced", "lightweight"}
        self.controller._used_level, config.offline_quality = "balanced", "lightweight"
        files = mock.MagicMock()
        files.list.return_value = [SimpleNamespace(key="offline_balanced", size=5_154_941_280), SimpleNamespace(key="offline_lightweight", size=1)]
        with mock.patch.object(translate_overlay, "moji_files", return_value=files), \
                mock.patch.object(translate_overlay.dialogs, "ask", return_value=answer) as ask, \
                mock.patch.object(offline.OfflineTranslator, "block"), mock.patch.object(offline.OfflineTranslator, "unblock"):
            self.controller.offer_to_delete_old_model()
            self.controller.offer_to_delete_old_model()  # only once
        return files, ask

    def test_offers_to_delete_the_old_model_and_says_how_much_that_frees(self):
        files, ask = self.switch(True)
        ask.assert_called_once()
        self.assertIn("5.2 GB", ask.call_args[0][2])
        files.remove.assert_called_once_with("offline_balanced")

    def test_keeping_it_is_remembered(self):
        files, ask = self.switch(False)
        files.remove.assert_not_called()
        self.assertEqual(config.offline_keep, "balanced")
        self.assertEqual(self.switch(False)[1].call_count, 0)


class TestOpacitySlider(FreshMoji):
    def test_the_slider_on_the_bar_and_settings_show_the_same(self):
        changed = []
        self.controller.bar_opacity_changed.connect(changed.append)
        QTest.mouseClick(self.control.bar.opacity, Qt.MouseButton.LeftButton)
        slider = self.control.menu.findChild(QSlider)
        self.assertEqual((slider.minimum(), slider.maximum(), slider.value()), (10, 100, config.control_bar_opacity))
        slider.setValue(40)
        self.assertAlmostEqual(self.control.bar.windowOpacity(), 0.4, delta=0.01)
        self.control.menu.close()
        self.assertEqual((config.control_bar_opacity, changed), (40, [40]))


if __name__ == "__main__":
    unittest.main()
