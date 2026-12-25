"""The test windows: they show text that changes the way it does in films, games and browsers.

Runs as a program of its own, like the programs that Moji translates, so drawing them never slows Moji's window down.
check.py tells it which scene to play. It answers with lines of JSON: what can be read on the screen, exactly where,
and since when. That is the truth which check.py compares Moji's translations with."""
import tests  # first: a temporary settings folder, and hands off the mouse

import json
import os
import sys
import threading
import time
from dataclasses import dataclass, replace

os.environ["QT_QPA_PLATFORM"] = "windows"  # these windows are meant to be seen

import cv2
import numpy as np
from PyQt6.QtCore import QObject, QPointF, QRect, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QApplication, QWidget

W, H = 1000, 540           # size of the test window
STRIP = (0, 380, W, 150)   # where its subtitles are: the region that is drawn around them
FLAGS = Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowDoesNotAcceptFocus

SUBTITLES = ["今日はいい天気だから散歩に行こう", "駅前の喫茶店で待っています", "昨日の約束を忘れたのか", "ごめん、すっかり忘れていた",
             "犯人はこの中にいる", "どうしてそんなことが言えるんだ", "窓の鍵が開いていたからだ", "明日の朝までに決めてくれ"]
CAPTIONS = [["みなさん", "こんにちは", "今日は", "新しい", "料理を", "紹介します"], ["まず", "野菜を", "細かく", "切って", "ください"],
            ["それから", "鍋に", "水を", "入れて", "火に", "かけます"]]
PAGE = ["新しい図書館が来月開館します", "週末は各地で雨の予報です", "市長が予算案を発表しました", "地元の高校が優勝しました", "電車の運賃が値上げされます"]
OTHER_TAB = ["有名な作家の講演会を開催", "海岸で清掃活動が行われた", "子ども向けの科学教室が人気", "冬の旅行におすすめの温泉", "古い橋の修理が始まりました"]
FURTHER_DOWN = ["秋の味覚を楽しむ祭りを開催", "駅ビルの工事が順調に進む"]
WINDOW = ["会員登録はこちらから", "お問い合わせ窓口の案内"]
MENU = ["装備を変更する", "持ち物を見る", "冒険を記録する"]
KOREAN = dict(language="ko", font="Malgun Gothic",
              page=["새로운 도서관이 다음 달에 문을 엽니다", "주말에는 전국에 비가 내리겠습니다", "지역 고등학교가 대회에서 우승했습니다"],
              window=["회원 가입은 여기에서", "자주 묻는 질문 보기"],
              subtitles=["오늘은 날씨가 좋으니까 산책하러 가자", "역 앞 카페에서 기다리고 있을게요", "어제 한 약속을 벌써 잊어버렸어",
                         "미안해 완전히 잊고 있었어"],
              caption=["여러분", " 안녕하세요", " 오늘은", " 새로운", " 요리를", " 소개하겠습니다"])
CHINESE = dict(language="zh", font="Microsoft YaHei UI",
               page=["新的图书馆下个月正式开放", "周末全国各地都会下雨", "歷史博物館今天免費參觀"],
               window=["请在这里注册会员", "查看常见问题解答"],
               subtitles=["今天天气很好我们去散步吧", "我在车站前面的咖啡店等你", "你忘记昨天的约定了吗", "对不起我完全忘记了"],
               caption=["大家好", "今天", "我要", "介绍", "一道", "新菜"])
# A game's main menu and its settings: many short labels
MENU_PAGES = [["対戦を始める", "練習場に入る", "仲間を招待する", "英雄を選択する", "衣装を変更する", "商店を開く", "報酬を受け取る",
               "任務を確認する", "戦績を見る", "順位表を見る", "お知らせを読む", "友達の一覧", "倉庫を整理する", "設定を変更する",
               "今日の任務を三回達成しよう", "新しい季節の戦いが始まりました", "期間限定の衣装が登場しました", "予約した仲間を待っています"],
              ["画面の明るさ", "音楽の音量", "効果音の大きさ", "言葉の設定", "字幕を表示する", "操作方法の変更", "照準の感度",
               "振動を止める", "画質を上げる", "影の品質", "垂直同期を使う", "通信の状態", "初期設定に戻す", "変更を保存する",
               "色の見え方を調整できます", "音声の会話を無効にします", "変更は再起動の後に反映されます", "敵の輪郭の色を選べます"]]
TALK = ["北の森には魔物が出るらしい", "気をつけて行くんだぞ", "王様がお前を呼んでいる"]


@dataclass(frozen=True)
class Text:
    text: str
    x: float
    y: float
    px: int = 28
    color: str = "#222222"
    outline: bool = False
    center: bool = False
    slot: str = ""         # texts with the same slot follow each other in one place, like subtitles
    growing: bool = False  # more words are still being added
    plain: bool = True     # nothing moves behind it, so its translation must stay the same to the pixel
    covered: bool = False
    font: str = "Yu Gothic UI"


def _path(t: Text):
    font = QFont(t.font)
    font.setPixelSize(t.px)
    font.setBold(t.outline)
    metrics = QFontMetricsF(font)
    x = t.x - metrics.horizontalAdvance(t.text) / 2 if t.center else t.x
    path = QPainterPath()
    path.addText(QPointF(x, t.y), font, t.text)
    return path


class Page(QWidget):
    def __init__(self, title, framed=False):
        super().__init__()
        self.setWindowFlags(FLAGS | (Qt.WindowType.Window if framed else Qt.WindowType.FramelessWindowHint))
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setWindowTitle(title)
        self.texts, self.back, self.behind = {}, "#ffffff", None  # behind: draws whatever is behind the texts
        self.started = time.perf_counter()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(self.back))
        if self.behind:
            self.behind(p, time.perf_counter() - self.started)
        for t in self.texts.values():
            path = _path(t)
            if t.outline:
                p.setPen(QPen(QColor("black"), t.px / 8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                              Qt.PenJoinStyle.RoundJoin))
                p.drawPath(path)
            p.fillPath(path, QColor(t.color))
        p.end()


def _film():
    """A picture that is larger than the window, so that the camera can move over it."""
    random = np.random.default_rng(7)
    rough = random.integers(20, 235, (12, 20, 3), np.uint8)
    picture = cv2.add(cv2.resize(rough, (W * 2, H * 2), interpolation=cv2.INTER_CUBIC),
                      random.integers(0, 14, (H * 2, W * 2, 3), np.uint8))
    return QImage(picture.tobytes(), W * 2, H * 2, W * 6, QImage.Format.Format_RGB888).copy()


class Stage(QObject):
    order = pyqtSignal(str)

    def __init__(self, screen):
        super().__init__()
        self.at = screen.geometry()
        self.page = Page("Moji test")
        x, y = self.at.x() + (self.at.width() - W) // 2, self.at.y() + (self.at.height() - H) // 2
        self.place = QRect(x, y, W, H)
        self.over = Page("Another window", framed=True)
        self.over.back = "#2b3140"
        self.film = _film()
        self.region = QRect(0, 0, W, H)
        self.animation = QTimer(self)
        self.animation.setTimerType(Qt.TimerType.PreciseTimer)
        self.animation.timeout.connect(self.page.update)
        self.order.connect(self.obey)
        self.script = None

    # ---- telling check.py ----

    def say(self, **what):
        print(json.dumps(what), flush=True)

    def physical(self, rect, widget=None):
        """A place in a window, in pixels of a screenshot of the region."""
        ratio, origin = self.page.devicePixelRatioF(), self.page.geometry().topLeft() + self.region.topLeft()
        move = (widget or self.page).geometry().topLeft() - origin
        return [round((v + d) * ratio, 1) for v, d in zip(rect.getCoords(), (move.x(), move.y()) * 2)]

    def truth(self):
        """What can be read now. Call it right after the windows have been drawn."""
        texts = []
        for page in (self.page, self.over):
            for key, t in page.texts.items() if page.isVisible() else ():
                rect = _path(t).boundingRect()
                texts.append(dict(key=key, text=t.text, rect=self.physical(rect, page), slot=t.slot, growing=t.growing,
                                  plain=t.plain, covered=t.covered))
        self.say(t=time.perf_counter(), texts=texts)

    def show_texts(self, **texts):
        """Add or change texts. None removes one."""
        for key, t in texts.items():
            if t is None:
                self.page.texts.pop(key, None)
            else:
                self.page.texts[key] = t
        self.page.repaint()
        self.truth()

    # ---- orders from check.py ----

    def obey(self, line):
        name, _, scene = line.partition(" ")
        if name == "prepare":
            self.over.hide()
            self.over.texts, self.page.texts = {}, {}
            self.page.back, self.page.behind = "#ffffff", None
            self.animation.stop()
            self.page.setGeometry(self.at if scene in ("screen", "menu") else self.place)
            self.region = QRect(*STRIP) if scene.endswith(("subtitles", "captions")) else self.page.rect()
            self.script = getattr(self, scene)()
            next(self.script)  # draws the background
            self.page.show()
            self.page.raise_()
            self.page.repaint()
            self.over.winId()
            ratio, place = self.page.devicePixelRatioF(), self.page.geometry().topLeft() + self.region.topLeft()
            # Qt only scales within a screen: its left and top edge are the same in both kinds of pixels
            left, top = (round(o + (v - o) * ratio) for v, o in ((place.x(), self.at.x()), (place.y(), self.at.y())))
            self.say(area=dict(left=left, top=top, width=int(self.region.width() * ratio),
                               height=int(self.region.height() * ratio)),
                     language={"korean": "ko", "chinese": "zh"}.get(scene.split("_")[0], "ja"),
                     windows=[int(self.page.winId()), int(self.over.winId())])
            self.truth()
        elif name == "play":
            self.step()
        elif name == "hide":
            self.page.hide()
            self.over.hide()
        elif name == "quit":
            QApplication.quit()

    def step(self):
        try:
            QTimer.singleShot(round(next(self.script) * 1000), Qt.TimerType.PreciseTimer, self.step)
        except StopIteration:
            self.say(done=time.perf_counter())

    # ---- scenes. Each yields how many seconds to wait ----

    def move_behind(self, draw):
        self.page.behind = draw
        self.animation.start(33)

    def draw_film(self, p, t):
        x, y = W / 2 + 0.45 * W * np.sin(t * 0.8), H / 2 + 0.45 * H * np.cos(t * 0.6)
        p.drawImage(QRectF(0, 0, W, H), self.film, QRectF(x, y, W, H))
        for i, color in enumerate(("#d33333", "#33bb66", "#eeeeee", "#111111")):
            p.fillRect(QRectF((t * 170 * (1 + i * .3) + i * 300) % (W + 200) - 100, 60 + i * 95, 90, 60), QColor(color))

    def subtitles(self):
        """Subtitles over a film. Most lines follow each other directly, and after every third one nobody speaks."""
        self.move_behind(self.draw_film)
        yield
        for i, line in enumerate(SUBTITLES):
            self.show_texts(sub=Text(line, W / 2, 490, 32, "#ffffff", True, True, "sub", plain=False))
            yield 1.5 + 0.08 * len(line)
            if i % 3 == 2 or line == SUBTITLES[-1]:
                self.show_texts(sub=None)
                yield 1.4

    def captions(self):
        """Live captions that get a word at a time, on a black bar."""
        self.page.back = "#111111"
        yield
        for n, words in enumerate(CAPTIONS):
            for i in range(len(words)):
                self.show_texts(caption=Text("".join(words[:i + 1]), 90, 480, 30, "#ffffff", slot="caption",
                                             growing=i + 1 < len(words)))
                yield 0.28
            yield 1.6
            if n == 1:
                self.show_texts(caption=None)
                yield 1.2
        self.show_texts(caption=None)
        yield 1

    def still(self):
        """Text that never changes, while other things on the screen do: nothing about its translation may change."""
        def behind(p, t):
            p.fillRect(QRectF(560, 40, 400, 220), QColor("#203040"))
            for i in range(5):  # a video next to the text
                p.fillRect(QRectF(560 + (t * 120 + i * 80) % 360, 60 + i * 38, 40, 26), QColor(["#d33", "#3b6", "#fc3"][i % 3]))
            p.setClipRect(QRectF(0, 330, W, 200))
            p.drawImage(QRectF(0, 330, W, 200), self.film, QRectF(W / 2 + 400 * np.sin(t * .8), 300, W, 200))
            p.setClipping(False)
            if t % 1 < 0.5:  # a blinking text cursor
                p.fillRect(QRectF(60, 290, 2, 26), QColor("#222222"))
        self.move_behind(behind)
        yield
        lines = {f"line{i}": Text(t, 60, 80 + 75 * i) for i, t in enumerate(PAGE[:3])}
        self.show_texts(**lines, film=Text(SUBTITLES[4], W / 2, 450, 34, "#ffffff", True, True, plain=False))
        yield 14
        self.show_texts(**{key: None for key in (*lines, "film")})
        yield 1.5

    def disappearing(self):
        """Texts go away without anything in their place, one by one and all at once. The others stay."""
        def behind(p, t):
            p.setClipRect(QRectF(0, 330, W, 210))
            p.drawImage(QRectF(0, 330, W, 210), self.film, QRectF(W / 2 + 400 * np.sin(t * .8), 300, W, 210))
            p.setClipping(False)
        self.move_behind(behind)
        yield
        lines = {f"line{i}": Text(t, 60, 70 + 75 * i) for i, t in enumerate(OTHER_TAB[:3])}
        film = Text(SUBTITLES[1], W / 2, 450, 34, "#ffffff", True, True, plain=False)
        for _ in range(2):
            self.show_texts(**lines, film=film)
            yield 3.5
            self.show_texts(line1=None)
            yield 1.5
            self.show_texts(film=None)
            yield 1.8
            self.show_texts(line0=None, line2=None)
            yield 1.5

    def covered(self):
        """A window comes up over a part of a page and goes away, then another tab, then the page is scrolled."""
        yield
        page = {f"line{i}": Text(t, 60, 70 + 95 * i) for i, t in enumerate(PAGE)}
        for _ in range(2):
            self.show_texts(**page)
            yield 3.5
            place = self.page.geometry()
            self.over.setGeometry(place.x() + 30, place.y() + 130, 700, 250)  # over the lines in the middle
            self.over.texts = {f"window{i}": Text(t, 60, 90 + 80 * i, color="#ffffff") for i, t in enumerate(WINDOW)}
            for key in ("line1", "line2", "line3"):
                self.page.texts[key] = replace(page[key], covered=True)
            self.over.show()
            self.over.raise_()
            self.over.repaint()
            self.truth()
            yield 2.5
            self.over.hide()
            self.page.texts.update(page)
            self.truth()
            yield 2.5
            self.page.setWindowTitle("Moji test, another tab")
            self.show_texts(**{key: None for key in page},
                            **{f"tab{i}": Text(t, 60, 70 + 95 * i) for i, t in enumerate(OTHER_TAB)})
            yield 3
            self.page.setWindowTitle("Moji test")
            self.show_texts(**{f"tab{i}": None for i in range(5)}, **page)
            yield 2.5
            scrolled = {key: replace(t, y=t.y - 190) if t.y > 200 else None for key, t in page.items()}
            down = {f"down{i}": Text(t, 60, 70 + 95 * (i + 3)) for i, t in enumerate(FURTHER_DOWN)}
            self.show_texts(**scrolled, **down)
            yield 3
            self.show_texts(**{key: None for key in (*page, *down)})
            yield 1.2

    def korean(self):
        return self.foreign_page(**KOREAN)

    def chinese(self):
        return self.foreign_page(**CHINESE)

    def korean_captions(self):
        return self.foreign_captions(**KOREAN)

    def chinese_captions(self):
        return self.foreign_captions(**CHINESE)

    def foreign_page(self, font, page, window, subtitles, **_):
        """Text that stays, subtitles over a video below it, and a window that comes over a part of the page."""
        def behind(p, t):
            p.setClipRect(QRectF(0, 330, W, 210))
            p.drawImage(QRectF(0, 330, W, 210), self.film, QRectF(W / 2 + 400 * np.sin(t * .8), 300, W, 210))
            p.setClipping(False)
        self.move_behind(behind)
        yield
        lines = {f"line{i}": Text(t, 60, 70 + 95 * i, font=font) for i, t in enumerate(page)}
        self.show_texts(**lines)
        yield 2.5
        for line in subtitles[:3]:
            self.show_texts(sub=Text(line, W / 2, 470, 34, "#ffffff", True, True, "sub", plain=False, font=font))
            yield 2.6
        self.show_texts(sub=None)
        yield 1
        yield from self.window_over(QRect(30, 120, 620, 190), ("line1", "line2"), window, font)
        self.show_texts(line0=None)
        yield 1
        self.show_texts(line1=None, line2=None)
        yield 1.2

    def window_over(self, rect, keys, texts, font="Yu Gothic UI"):
        """Another window comes up over these texts and goes away again."""
        before = {key: self.page.texts[key] for key in keys}
        self.over.setGeometry(rect.translated(self.page.geometry().topLeft()))
        self.over.texts = {f"window{i}": Text(t, 60, 65 + 75 * i, color="#ffffff", font=font) for i, t in enumerate(texts)}
        self.page.texts.update({key: replace(t, covered=True) for key, t in before.items()})
        self.over.show()
        self.over.raise_()
        self.over.repaint()
        self.truth()
        yield 2.5
        self.over.hide()
        self.page.texts.update(before)
        self.truth()
        yield 2

    def foreign_captions(self, font, subtitles, caption, **_):
        self.move_behind(self.draw_film)
        yield
        for line in subtitles:
            self.show_texts(sub=Text(line, W / 2, 490, 32, "#ffffff", True, True, "sub", plain=False, font=font))
            yield 2.2
        self.show_texts(sub=None)
        yield 1.2
        self.animation.stop()
        self.page.back, self.page.behind = "#111111", None
        self.page.repaint()
        yield 0.5
        for i in range(len(caption)):
            self.show_texts(caption=Text("".join(caption[:i + 1]), 90, 480, 30, "#ffffff", slot="caption",
                                         growing=i + 1 < len(caption), font=font))
            yield 0.28
        yield 1.6
        self.show_texts(caption=None)
        yield 1

    def screen(self):
        """The whole screen: a page with a column of links, and a video with subtitles that goes on beside it."""
        film = QRectF(600, 330, 640, 330)

        def behind(p, t):
            p.fillRect(QRectF(0, 0, self.page.width(), 40), QColor("#e4e7ee"))
            p.drawImage(film, self.film, QRectF(W / 2 + 400 * np.sin(t * .8), 300, 640, 330))
        self.move_behind(behind)
        yield
        page = {f"line{i}": Text(t, 60, 120 + 95 * i) for i, t in enumerate(PAGE)}
        side = {f"side{i}": Text(t, 640, 120 + 80 * i, 24) for i, t in enumerate(OTHER_TAB[:3])}

        def subtitle(line):
            return Text(line, 920, 630, 30, "#ffffff", True, True, "sub", plain=False)
        self.show_texts(**page, **side)
        yield 5
        for line in SUBTITLES[:4]:
            self.show_texts(sub=subtitle(line))
            yield 2.8
        self.show_texts(sub=None)
        yield 1.2
        # Its lower edge cuts through the letters of line3, so what is left of them can't be read
        yield from self.window_over(QRect(30, 160, 480, 230), ("line1", "line2", "line3"), WINDOW)
        self.show_texts(side1=None)
        yield 1.2
        # Another page
        self.show_texts(**{key: None for key in (*page, "side0", "side2")},
                        **{f"down{i}": Text(t, 60, 160 + 110 * i, 30) for i, t in enumerate(FURTHER_DOWN)})
        yield 3
        self.show_texts(down0=None, down1=None)
        yield 1.2

    def menu(self):
        """The whole screen: a game's menu with moving pictures behind all of it. Another page, and back again."""
        w, h = self.page.width(), self.page.height()

        def behind(p, t):
            p.drawImage(QRectF(0, 0, w, h), self.film, QRectF(W / 2 + 400 * np.sin(t * .5), H / 2 + 200 * np.cos(t * .4), W, H))
            p.fillRect(QRectF(0, 0, w, h), QColor(10, 14, 30, 130))
            for i in range(14):  # sparks
                p.fillRect(QRectF((i * 137 + t * (40 + 9 * i)) % w, h - (i * 71 + t * (90 + 13 * i)) % h, 5, 5), QColor("#ffd890"))
        self.move_behind(behind)
        yield
        pages = [{f"label{i}": Text(t, w * (.05 + .32 * (i % 3)), h * (.13 + .145 * (i // 3)), 26, "#ffffff", plain=False,
                                     slot=f"label{i}")
                  for i, t in enumerate(page)} for page in MENU_PAGES]
        self.show_texts(**pages[0])
        yield 9
        self.show_texts(**pages[1])
        yield 9
        self.show_texts(**pages[0])
        yield 4
        self.show_texts(**dict.fromkeys(pages[0]))
        yield 1.5

    def game(self):
        """A menu that stays, a countdown, and dialogue that is typed letter by letter."""
        def behind(p, t):
            p.drawImage(QRectF(0, 0, W, H), self.film, QRectF(200 + t * 8, 200, W, H))
            p.fillRect(QRectF(40, 40, 330, 230), QColor("#1b2238"))
            p.fillRect(QRectF(80, 380, 840, 110), QColor("#101418"))
        self.move_behind(behind)
        yield
        self.show_texts(**{f"menu{i}": Text(t, 70, 100 + 65 * i, 28, "#f4f4f4") for i, t in enumerate(MENU)})
        started, written = time.perf_counter(), 0
        seconds = 0

        def timer():
            return Text(f"残り時間{90 - seconds}秒", 640, 100, 28, "#ffffff", True, slot="timer", plain=False)
        for line in TALK:
            for n in range(1, len(line) + 1):
                self.show_texts(timer=timer(), talk=Text(line[:n], 130, 445, 32, "#ffffff", slot="talk",
                                                         growing=n < len(line)))
                yield 0.07
            for _ in range(6):
                yield 0.4
                if int(time.perf_counter() - started) != seconds:
                    seconds = int(time.perf_counter() - started)
                    self.show_texts(timer=timer())
        self.show_texts(timer=None, talk=None, **{f"menu{i}": None for i in range(len(MENU))})
        yield 1.5


def main():
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    screens = app.screens()
    others = [s for s in screens if s is not app.primaryScreen()]
    number = int(sys.argv[1])
    stage = Stage(screens[number - 1] if number else (others or screens)[0])

    def listen():
        for line in sys.stdin:
            stage.order.emit(line.strip())
        stage.order.emit("quit")
        time.sleep(1)
        os._exit(0)  # check.py is gone: never leave a window behind
    threading.Thread(target=listen, daemon=True).start()
    stage.say(ready=True)
    app.exec()


if __name__ == "__main__":
    main()
