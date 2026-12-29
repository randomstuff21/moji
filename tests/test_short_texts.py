"""In a menu, one letter often makes all the difference: Left and Right, Online and Offline, Red Team and Blue Team.
All pairs are real ones from the menus of SuperTuxKart in the three languages."""
import tests  # first: a temporary settings folder, and hands off the mouse

import unittest
from unittest import mock

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from meikipop.config.config import config
from meikipop.translate import watch
from meikipop.translate.worker import TranslateWorker, _may_be_a_slip, _same_text
from tests.test_overlay_follows import FollowCase, Screen, noise

PAIRS = {
    "zh": [("单人游戏", "多人游戏"), ("已启用", "已禁用"), ("已安装", "未安装"), ("右扳机", "左扳机"), ("回格键", "回车键"), ("选择赛车", "选择赛道"),
           ("横向分屏", "竖向分屏"), ("红队取胜", "蓝队取胜"), ("方向键上", "方向键下"), ("加入了红队", "加入了蓝队"), ("右鼠标按钮", "左鼠标按钮"),
           ("右摇杆向上", "右摇杆向左")],
    "ja": [("オフライン", "オンライン"), ("軽量級", "重量級"), ("赤チーム", "青チーム"), ("右へ曲がる", "左へ曲がる"), ("カートの数", "カートの色"),
           ("コース", "コース集"), ("スタート", "再スタート"), ("インストール", "未インストール"), ("変換キー", "無変換キー"), ("サーバーを作る", "サーバーを出る"),
           ("中マウスボタン", "右マウスボタン"), ("右スティック上", "右スティック下"), ("X軸の感度", "Y軸の感度"),
           ("中級チャレンジをクリアしました! ポイントを獲得しました。", "初級チャレンジをクリアしました! ポイントを獲得しました。")],
    "ko": [("활성화", "비활성화"), ("우회전", "좌회전"), ("매우 낮음", "매우 높음"), ("매우 작게", "매우 크게"), ("동적 조명 끄기", "동적 조명 켜기"),
           ("앤티앨리어싱 꺼짐", "앤티앨리어싱 켜짐"), ("비밀번호", "새 비밀번호"), ("로그인", "로그인 중"), ("카트 색", "카트 수"), ("경주 설정", "새 경주 설정"),
           ("고급 경주를 마칩니다", "초급 경주를 마칩니다"), ("기본 바퀴 수보다 많이 경주합니다", "기본 바퀴 수보다 적게 경주합니다")],
}


class TestTheRule(unittest.TestCase):
    def test_one_other_letter_in_a_short_text_is_another_text(self):
        for language, pairs in PAIRS.items():
            for a, b in pairs:
                with self.subTest(language, a=a, b=b):
                    self.assertFalse(_same_text(a, b))
                    self.assertFalse(_same_text(b, a))
                    self.assertFalse(_same_text(a, b, ignore_numbers=True))

    def test_spaces_and_signs_are_not_letters(self):
        for a, b in (("设置…", "设置"), ("レースを続ける", "レースを続ける。"), ("경주 다시 시작", "경주다시시작"), ("音量：", "音量:"), ("ＦＰＳ設定", "FPS設定")):
            with self.subTest(a=a, b=b):
                self.assertTrue(_same_text(a, b))

    def test_numbers(self):
        self.assertFalse(_same_text("残り10周", "残り11周"))
        self.assertTrue(_same_text("残り10周", "残り11周", ignore_numbers=True))
        self.assertFalse(_same_text("右10", "左11", ignore_numbers=True))  # the number changed, but so did the word

    def test_a_long_sentence_may_have_a_slip_in_it(self):
        text = "スワッパー、使うと箱がバナナ、ニトロが風船ガムにそれぞれ入れ替わります。"
        self.assertTrue(_same_text(text, text.replace("ニトロ", "二トロ")))
        self.assertFalse(_same_text(text, text.replace("バナナ", "ケーキ")))

    def test_the_same_place_may_be_misread(self):
        self.assertTrue(_may_be_a_slip("ポーズ", "ボーズ"))
        self.assertTrue(_may_be_a_slip("設定を変更する", "設定を変史する"))
        self.assertFalse(_may_be_a_slip("設定", "音量"))


class TestInAMenu(FollowCase):
    def play(self, *pages):
        """The translation of each text, page after page."""
        found = []
        for page in pages:
            self.screen.texts = page
            self.look(12)
            found.append({b.original: b.translated for b in self.shown if b.shown})
        return found

    def test_each_text_of_a_pair_gets_its_own_translation(self):
        for language, pairs in PAIRS.items():
            with mock.patch.object(config, "translate_source_lang", language):
                for a, b in pairs:
                    a, b = a.replace(" ", ""), b.replace(" ", "")
                    if len(b) > 15:
                        continue  # wider than the pretend screen
                    for name, places in {"the same place": (100, 100), "another place": (100, 400)}.items():
                        with self.subTest(language, a=a, b=b, where=name):
                            self.worker.reset()
                            self.asked.clear()
                            menu, other = [("設定を変更する" if language != "ko" else "언어를바꾸다", 440, 500)], []
                            first, second, back = self.play([*menu, (a, 100, places[0])], [*menu, (b, 100, places[1])], [*menu, (a, 100, places[0])])
                            self.assertEqual(first.get(a), f"T {a}")
                            self.assertEqual(second.get(b), f"T {b}")
                            self.assertEqual(back.get(a), f"T {a}")

    def test_both_on_one_page(self):
        for language, pairs in PAIRS.items():
            with mock.patch.object(config, "translate_source_lang", language):
                self.worker.reset()
                texts = [(t.replace(" ", ""), 60 + 380 * (i % 2), 40 + 40 * n) for n, pair in enumerate(pairs) if len(pair[1]) < 12 for i, t in enumerate(pair)]
                self.screen = Screen(*texts)
                (found,) = self.play(texts)
                for text, _, _ in texts:
                    self.assertEqual(found.get(text), f"T {text}")

    def test_a_label_that_was_only_recognized_by_its_shape_is_read_again(self):
        """Over a moving picture, a menu comes back when most of its labels look much like before. One of them may be another one."""
        labels = [("設定を変更する", 100, 60), ("装備を強化する", 100, 140), ("仲間を呼ぶ", 100, 220), ("地図を見る", 100, 300)]
        self.screen.behind = noise(1)
        self.play([*labels, ("右へ曲がる", 100, 380)], [("物語を続ける", 440, 500)])
        self.screen.behind = noise(2)
        with mock.patch.object(watch.Watched, "is_back", lambda *a: True):
            self.screen.texts = [*labels, ("左へ曲がる", 100, 380)]
            self.look(20)
        self.assertEqual({b.original: b.translated for b in self.shown if b.shown}.get("左へ曲がる"), "T 左へ曲がる")


class Frame:
    def __init__(self, pixels):
        self.pixels = pixels


class TestRealLetters(unittest.TestCase):
    """The same with real letters: a text is also known by its picture, without reading it."""
    FONTS = {"zh": "msyh.ttc", "ja": "YuGothM.ttc", "ko": "malgun.ttf"}

    def picture(self, text, font, size, moving=0):
        image = np.full((120, 900, 3), (60, 90, 40), np.uint8)
        if moving:
            image = np.random.default_rng(moving).integers(30, 110, (6, 45, 3), np.uint8).repeat(20, 0).repeat(20, 1)
        image = Image.fromarray(image)
        ImageDraw.Draw(image).text((30, 30), text, (250, 250, 250), font=font)
        return np.dstack([np.asarray(image), np.full((120, 900), 255, np.uint8)])

    def test_the_picture_of_the_other_text_is_not_taken_for_it(self):
        for language, pairs in PAIRS.items():
            for size in (18, 26, 40):
                try:
                    font = ImageFont.truetype(self.FONTS[language], size)
                except OSError:
                    self.skipTest("this font is not installed")
                for a, b in pairs:
                    if max(font.getlength(a), font.getlength(b)) > 820:
                        continue
                    for moving in (0, 1):
                        with self.subTest(language, a=a, b=b, size=size, moving=moving):
                            before = self.picture(a, font, size, moving)
                            x0, y0, x1, y1 = font.getbbox(a)
                            w = watch.Watched(before, [(30 + x0, 30 + y0, 30 + x1, 30 + y1)], size)
                            rect, near = TranslateWorker._surroundings(Frame(before), w.rect, size)
                            self.assertTrue(w.is_exactly(before, near, rect))
                            self.assertFalse(w.is_exactly(self.picture(b, font, size, 2 * moving), near, rect))


if __name__ == "__main__":
    unittest.main()
