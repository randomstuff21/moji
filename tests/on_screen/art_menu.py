"""Game menus whose letters lie directly on moving art: no calm panel behind them, figures that walk past, brush strokes, slanted
buttons, icons close by, and drawings that look like letters but say nothing.

    venv/Scripts/python -m tests.on_screen.art_menu                     the Japanese menu, 16 s
    venv/Scripts/python -m tests.on_screen.art_menu korean_art_menu     the Korean one
    ... --misreads 0.3 --save before                                    as in game_menu.py, which does the playing and judging

Nothing is shown on the screen, and the mouse isn't used."""
import tests  # first: a temporary settings folder, and hands off the mouse

import math
import os
import random
import sys

if __name__ == "__main__":
    os.environ["QT_QPA_PLATFORM"] = "windows"  # the real fonts. No window is ever shown

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF

from tests.on_screen import game_menu
from tests.on_screen.game_menu import SOLID, _menu

JAPANESE = _menu([
    ("冒険に出る", "Go on an Adventure", .06, .17, 56, "slanted", "left", "bolt"),
    ("仲間", "Allies", .06, .25, 42, "slanted", "left", "shield"),
    ("武器庫", "Armory", .06, .32, 42, "slanted", "left", "gem"),
    ("図書館", "Library", .06, .39, 42, "slanted", "left", "house"),
    ("世界地図", "World Map", .06, .46, 42, "slanted", "left", "star"),
    ("剣士の誇り", "Pride of the Swordsman", .36, .16, 56, "decorative"),
    ("第三章が始まる", "Chapter Three Begins", .36, .21, 26, "outlined"),
    ("月夜の決闘", "Moonlit Duel", .36, .34, 48, "brush"),
    ("今夜九時から", "From nine tonight", .36, .385, 24, "outlined"),
    ("光の贈り物", "Gift of Light", .68, .16, 42, "glowing", "left", "gem"),
    ("毎日もらえる", "Get one every day", .68, .205, 24, "outlined"),
    ("新しい衣装", "New Outfits", .68, .32, 42, "glowing", "left", "star"),
    ("嵐の王", "King of Storms", .68, .43, 52, "brush"),
    ("技を磨く", "Sharpen Your Skills", .68, .55, 30, "outlined", "left", "bolt"),
    ("順位を見る", "View Rankings", .68, .60, 30, "outlined", "left", "star"),
    ("友達を探す", "Find Friends", .68, .65, 30, "outlined", "left", "shield"),
    ("出発する", "Set Off", .85, .88, 52, "slanted", "center"),
    ("音楽", "Music", .20, .94, 28, "outlined", "left", "star"),
    ("手紙", "Letters", .30, .94, 28, "outlined", "left", "gem"),
    ("助けを呼ぶ", "Call for Help", .40, .94, 28, "outlined", "left", "bolt"),
])
KOREAN = _menu([
    ("모험 떠나기", "Go on an Adventure", .06, .17, 56, "slanted", "left", "bolt"),
    ("동료", "Allies", .06, .25, 42, "slanted", "left", "shield"),
    ("무기고", "Armory", .06, .32, 42, "slanted", "left", "gem"),
    ("도서관", "Library", .06, .39, 42, "slanted", "left", "house"),
    ("세계 지도", "World Map", .06, .46, 42, "slanted", "left", "star"),
    ("검사의 자부심", "Pride of the Swordsman", .36, .16, 56, "decorative"),
    ("세 번째 장이 시작됩니다", "Chapter Three Begins", .36, .21, 26, "outlined"),
    ("달밤의 결투", "Moonlit Duel", .36, .34, 48, "brush"),
    ("오늘 밤 아홉 시부터", "From nine tonight", .36, .385, 24, "outlined"),
    ("빛의 선물", "Gift of Light", .68, .16, 42, "glowing", "left", "gem"),
    ("매일 받을 수 있어요", "Get one every day", .68, .205, 24, "outlined"),
    ("새로운 의상", "New Outfits", .68, .32, 42, "glowing", "left", "star"),
    ("폭풍의 왕", "King of Storms", .68, .43, 52, "brush"),
    ("기술 연마", "Sharpen Your Skills", .68, .55, 30, "outlined", "left", "bolt"),
    ("순위 보기", "View Rankings", .68, .60, 30, "outlined", "left", "star"),
    ("친구 찾기", "Find Friends", .68, .65, 30, "outlined", "left", "shield"),
    ("출발하기", "Set Off", .85, .88, 52, "slanted", "center"),
    ("음악", "Music", .20, .94, 28, "outlined", "left", "star"),
    ("편지", "Letters", .30, .94, 28, "outlined", "left", "gem"),
    ("도움 요청", "Call for Help", .40, .94, 28, "outlined", "left", "bolt"),
])
MENUS = {"art_menu": ("ja", JAPANESE), "korean_art_menu": ("ko", KOREAN)}

# Drawings made of strokes, as an emblem or a game's logo has them. They say nothing, so nothing may be drawn over them.
# x, y and size as parts of the screen's height and width, then the strokes in a square of 1 x 1
EMBLEMS = (
    (.53, .60, .10, ((.1, .1, .9, .9), (.9, .1, .1, .9), (.05, .25, .28, .02), (.95, .25, .72, .02))),     # crossed swords
    (.44, .62, .08, ((.2, 0, .2, 1), (.8, 0, .8, 1), (.2, .2, .8, .2), (.2, .5, .8, .5), (.2, .8, .8, .8))),  # a ladder
    (.08, .66, .12, ((.5, 0, .5, 1), (.5, 0, .1, .4), (.5, 0, .9, .4), (.2, .7, .8, .7))),                  # an arrow on a stand
    (.20, .68, .09, ((0, 1, .5, 0), (.5, 0, 1, 1), (.25, .55, .75, .55), (.5, .55, .5, 1))),                # a tent
)


def brush(path, px) -> QPainterPath:
    """The same letters with rough edges, as if painted with a dry brush."""
    numbers, rough = random.Random(5), QPainterPath()
    for polygon in path.toSubpathPolygons():
        points = [polygon.at(i) for i in range(polygon.count())]
        fine = []
        for a, b in zip(points, points[1:]):
            steps = max(1, round(math.hypot(b.x() - a.x(), b.y() - a.y()) / (px * .12)))
            fine += [a + (b - a) * (i / steps) for i in range(steps)]
        rough.addPolygon(QPolygonF([q + QPointF(numbers.uniform(-1, 1), numbers.uniform(-1, 1)) * px * .022 for q in fine]))
        rough.closeSubpath()
    return rough


class ArtMenu(game_menu.MadeUp):
    def __init__(self, scene, w=1920, h=1080):
        game_menu.MENUS.setdefault(scene, MENUS[scene])
        super().__init__(scene, w, h)
        self.rough = {l.text: brush(game_menu.path(l, w, h), l.px * h / 1080) for l in self.labels if l.kind == "brush"}
        self.calm = [l for l in self.labels if l.kind != "brush"]
        numbers = random.Random(3)
        self.leaves = [(numbers.random(), numbers.random(), numbers.uniform(.5, 1.5)) for _ in range(40)]

    def _figure(self, p, x, y, size, t, coat, hair):
        """Somebody with a coat and long hair in the wind, half as high as the screen."""
        p.setPen(Qt.PenStyle.NoPen)
        body = QPainterPath(QPointF(x, y - size * .30))
        sway = math.sin(t * 1.3 + x) * size * .04
        body.cubicTo(x + size * .28, y - size * .1, x + size * .22 + sway, y + size * .3, x + size * .30 + sway, y + size * .55)
        body.lineTo(x - size * .30 + sway, y + size * .55)
        body.cubicTo(x - size * .22 + sway, y + size * .3, x - size * .28, y - size * .1, x, y - size * .30)
        shade = QLinearGradient(x - size * .3, y, x + size * .3, y)
        shade.setColorAt(0, QColor(coat).darker(150))
        shade.setColorAt(1, QColor(coat).lighter(130))
        p.fillPath(body, shade)
        p.setBrush(QColor("#f0cdb6"))
        p.drawEllipse(QPointF(x, y - size * .38), size * .10, size * .12)
        for i in range(9):
            lock = QPainterPath(QPointF(x - size * .09 + i * size * .022, y - size * .48))
            wind = math.sin(t * 2 + i * .7) * size * .05
            lock.cubicTo(x + size * .10 + i * size * .02, y - size * .45, x + size * .2 + wind, y - size * .3,
                         x + size * (.26 + .02 * i) + wind, y - size * (.12 - .015 * i))
            p.strokePath(lock, QPen(QColor(hair), size * .022, *SOLID))
        p.strokePath(self._line(x - size * .34, y + size * .30, x + size * .30, y - size * .28), QPen(QColor("#dfe8f5"), size * .025, *SOLID))

    @staticmethod
    def _line(x0, y0, x1, y1):
        line = QPainterPath(QPointF(x0, y0))
        line.lineTo(x1, y1)
        return line

    def frame(self, now):
        w, h = self.size
        t = now - self.started
        image = game_menu.QImage(w, h, game_menu.QImage.Format.Format_RGB32)
        p = QPainter(image)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.drawImage(QRectF(0, 0, w, h), self.picture, QRectF(360 + 320 * math.sin(t * .5), 210 + 190 * math.cos(t * .4), 1280, 720))
        p.fillRect(QRectF(0, 0, w, h), QColor(20, 12, 40, 70))
        self._figure(p, w * ((.10 + t * .035) % 1.3 - .15), h * .50, h * .75, t, "#7a2f45", "#1c1430")  # they walk past the labels
        self._figure(p, w * (1.15 - (.30 + t * .045) % 1.3), h * .55, h * .65, t + 4, "#2f5f7a", "#d9b25a")
        for x, y, speed in self.leaves:
            at = QPointF((x + t * .05 * speed) % 1.05 * w, (y + t * .08 * speed) % 1.05 * h)
            p.fillRect(QRectF(at.x(), at.y(), 9 * speed, 5 * speed), QColor(255, 190, 205, 210))
        for x, y, size, strokes in EMBLEMS:
            for color, thick in (("#1a1022", .16), ("#e6d3a0", .09)):
                for x0, y0, x1, y1 in strokes:
                    s = size * h
                    p.strokePath(self._line(x * w + x0 * s, y * h + y0 * s, x * w + x1 * s, y * h + y1 * s), QPen(QColor(color), s * thick, *SOLID))
        for label in self.calm:
            game_menu.draw_label(p, label, w, h, t)
        for label in self.labels:
            if label.kind == "brush":
                p.setPen(QPen(QColor(24, 8, 14), label.px * h / 1080 / 8, *SOLID))
                p.drawPath(self.rough[label.text])
                p.fillPath(self.rough[label.text], QColor("#ffe9e0"))
        p.end()
        return image.constBits().asstring(image.sizeInBytes())


def main():
    game_menu.PANELS = ()  # nothing calm lies behind these letters
    game_menu.MENUS.clear()
    game_menu.MENUS.update(MENUS)
    game_menu.MadeUp = ArtMenu
    if len(sys.argv) < 2 or sys.argv[1].startswith("-"):
        sys.argv.insert(1, "art_menu")
    game_menu.main()


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
    sys.stdout.flush()
    os._exit(0)
