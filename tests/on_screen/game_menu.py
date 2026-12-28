"""A game's main menu with the letters that real games use: slanted, outlined, glowing and decorative, beside icons and close
together. A player saw translations flicker, sit beside their text and run into each other in such a menu.

    venv/Scripts/python -m tests.on_screen.game_menu                    the Japanese menu, 16 s. korean_game_menu: the Korean one
    ... --video clip.mp4                                                a recording instead. Keep recordings out of the repo
    ... --misreads 0.3                                              every third label is read wrongly each time
    ... --save before                                                   dist/verify/game-before.json and pictures

Nothing is shown on the screen: the pictures are drawn here. The OCR, the translate worker and the placing are the real ones,
only the overlay's window isn't there. So a flash of the window itself is only seen by check.py."""
import tests  # first: a temporary settings folder, and hands off the mouse

import argparse
import dataclasses
import json
import math
import os
import random
import sys
import threading
import time
from collections import Counter
from dataclasses import dataclass, replace
from pathlib import Path
from types import SimpleNamespace

if __name__ == "__main__":
    os.environ["QT_QPA_PLATFORM"] = "windows"  # the real fonts. No window is ever shown

import numpy as np
from PyQt6.QtCore import QEventLoop, QPointF, QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QTransform
from PyQt6.QtWidgets import QApplication

from meikipop.gui import blend

NEAR = 3        # pixels that a translation may be away from its original's edge or center, and from its middle line
SOLID = Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin


@dataclass(frozen=True)
class Label:
    text: str
    english: str
    x: float                # share of the width: its left edge, center or right edge
    y: float                # share of the height: its baseline
    px: int
    kind: str = "plain"     # plain, slanted, outlined, glowing, decorative
    align: str = "left"
    icon: str = ""          # drawn to the left of it


def _menu(rows):
    return [Label(*row) for row in rows]


JAPANESE = _menu([
    ("プレイ", "Play", .055, .20, 58, "slanted", "left", "bolt"),
    ("ホーム", "Home", .055, .29, 40, "slanted", "left", "house"),
    ("ヒーロー", "Heroes", .055, .36, 40, "slanted", "left", "shield"),
    ("ショップ", "Shop", .055, .43, 40, "slanted", "left", "gem"),
    ("ギャラリー", "Gallery", .055, .50, 40, "slanted", "left", "star"),
    ("対戦の記録", "Match History", .055, .57, 40, "slanted", "left", "bolt"),
    ("竜の祭典", "Dragon Festival", .40, .18, 54, "decorative"),
    ("残り12日5時間", "12 days 5 hours left", .40, .222, 22, "plain"),
    ("強くなって期間限定で再登場", "Back stronger for a limited time", .40, .262, 24, "outlined"),
    ("冬の特典", "Winter Bonus", .40, .40, 40, "glowing", "left", "gem"),
    ("期間限定の催し", "Limited Event", .40, .445, 26, "slanted"),
    ("残り2日7時間", "2 days 7 hours left", .40, .482, 22, "plain"),
    ("新しい遊び方", "New Mode", .70, .18, 44, "glowing", "left", "star"),
    ("滅びへの道", "Road to Ruin", .70, .235, 38, "decorative"),
    ("仲間を招待", "Invite Friends", .70, .40, 30, "outlined", "left", "shield"),
    ("任務を確認", "Check Missions", .70, .45, 30, "outlined", "left", "star"),
    ("報酬を受け取る", "Claim Rewards", .70, .50, 30, "outlined", "left", "gem"),
    ("対戦を始める", "Start Match", .84, .87, 48, "slanted", "center"),
    ("設定", "Settings", .30, .93, 28, "outlined", "left", "gem"),
    ("会話", "Chat", .40, .93, 28, "outlined", "left", "bolt"),
    ("お知らせ", "News", .50, .93, 28, "outlined", "left", "star"),
])
KOREAN = _menu([
    ("플레이", "Play", .055, .20, 58, "slanted", "left", "bolt"),
    ("영웅", "Heroes", .055, .29, 40, "slanted", "left", "shield"),
    ("상점", "Shop", .055, .36, 40, "slanted", "left", "gem"),
    ("갤러리", "Gallery", .055, .43, 40, "slanted", "left", "star"),
    ("경기 기록", "Match History", .055, .50, 40, "slanted", "left", "bolt"),
    ("용의 축제", "Dragon Festival", .40, .18, 54, "decorative"),
    ("12일 5시간 남음", "12 days 5 hours left", .40, .222, 22, "plain"),
    ("더 강해져서 돌아왔습니다", "Back and stronger than ever", .40, .262, 24, "outlined"),
    ("겨울 보상", "Winter Rewards", .40, .40, 40, "glowing", "left", "gem"),
    ("기간 한정 행사", "Limited Event", .40, .445, 26, "slanted"),
    ("새로운 모드", "New Mode", .70, .18, 44, "glowing", "left", "star"),
    ("파멸의 길", "Road to Ruin", .70, .235, 38, "decorative"),
    ("친구 초대", "Invite Friends", .70, .40, 30, "outlined", "left", "shield"),
    ("임무 확인", "Check Missions", .70, .45, 30, "outlined", "left", "star"),
    ("보상 받기", "Claim Rewards", .70, .50, 30, "outlined", "left", "gem"),
    ("경기 시작", "Start Match", .84, .87, 48, "slanted", "center"),
    ("설정", "Settings", .30, .93, 28, "outlined", "left", "gem"),
    ("채팅", "Chat", .40, .93, 28, "outlined", "left", "bolt"),
])
MENUS = {"game_menu": ("ja", JAPANESE), "korean_game_menu": ("ko", KOREAN)}
SLANT = {"slanted": 0.21, "decorative": 0.16}   # how far a letter leans to the right, as a part of its height


def path(label, w, h) -> QPainterPath:
    font = QFont("Malgun Gothic" if any("가" <= c <= "힣" for c in label.text) else "Yu Gothic UI")
    font.setPixelSize(round(label.px * h / 1080))
    font.setWeight(QFont.Weight.Normal if label.kind == "plain" else QFont.Weight.Black)
    letters = QPainterPath()
    letters.addText(QPointF(0, 0), font, label.text)
    slant = SLANT.get(label.kind, 0)
    wide = 0.86 if label.kind == "decorative" else 1.0
    letters = QTransform(wide, 0, -slant, 1, 0, 0).map(letters)
    box = letters.boundingRect()
    x = label.x * w - {"left": box.left(), "center": box.center().x(), "right": box.right()}[label.align]
    return letters.translated(x, label.y * h)


def icon_rect(label, w, h) -> QRectF:
    box = path(label, w, h).boundingRect()
    side = box.height() * 1.05
    return QRectF(box.left() - side - 0.28 * label.px * h / 1080, box.center().y() - side / 2, side, side)


def _icon(p, kind, r):
    shape = QPainterPath()
    x, y, s = r.x(), r.y(), r.width()

    def polygon(*points):
        shape.moveTo(x + points[0][0] * s, y + points[0][1] * s)
        for a, b in points[1:]:
            shape.lineTo(x + a * s, y + b * s)
        shape.closeSubpath()
    if kind == "bolt":
        polygon((.6, 0), (.15, .55), (.45, .55), (.35, 1), (.85, .4), (.55, .4))
    elif kind == "house":
        polygon((.5, .02), (1, .5), (.82, .5), (.82, .98), (.6, .98), (.6, .65), (.4, .65), (.4, .98), (.18, .98), (.18, .5), (0, .5))
    elif kind == "shield":
        polygon((.5, 0), (.95, .15), (.9, .6), (.5, 1), (.1, .6), (.05, .15))
        polygon((.5, .2), (.72, .28), (.68, .55), (.5, .75), (.32, .55), (.28, .28))
    elif kind == "gem":
        polygon((.25, .1), (.75, .1), (1, .4), (.5, 1), (0, .4))
        polygon((.3, .4), (.7, .4), (.5, .8))
    else:
        polygon(*((.5 + (.5 if i % 2 == 0 else .2) * math.sin(i * math.pi / 5), .52 - (.5 if i % 2 == 0 else .2) * math.cos(i * math.pi / 5))
                  for i in range(10)))
    p.setPen(QPen(QColor(10, 14, 30), max(1.5, s / 14), *SOLID))
    p.drawPath(shape)
    p.fillPath(shape, QColor("#ffd34d"))


def draw_label(p, label, w, h, t):
    letters = path(label, w, h)
    box, px = letters.boundingRect(), label.px * h / 1080
    if label.icon:
        _icon(p, label.icon, icon_rect(label, w, h))
    if label.kind == "glowing":
        light = 0.55 + 0.45 * math.sin(t * 2.2 + label.y * 9)
        for width, alpha in ((px * .5, 28), (px * .33, 40), (px * .18, 60)):
            p.setPen(QPen(QColor(90, 190, 255, round(alpha * light)), width, *SOLID))
            p.drawPath(letters)
        p.fillPath(letters, QColor("#f2fbff"))
    elif label.kind == "outlined":
        p.setPen(QPen(QColor(12, 14, 26), px / 7, *SOLID))
        p.drawPath(letters)
        p.fillPath(letters, QColor("#ffffff"))
    elif label.kind == "slanted":
        p.setPen(QPen(QColor(20, 20, 34), px / 9, *SOLID))
        p.drawPath(letters)
        p.fillPath(letters, QColor("#fff7dc"))
    elif label.kind == "decorative":  # gold with a thick edge, a shadow and a scratch through the letters
        p.fillPath(letters.translated(px * .06, px * .07), QColor(0, 0, 0, 160))
        p.setPen(QPen(QColor(70, 18, 20), px / 6, *SOLID))
        p.drawPath(letters)
        gold = QLinearGradient(box.topLeft(), box.bottomLeft())
        gold.setColorAt(0, QColor("#fff3b8"))
        gold.setColorAt(.5, QColor("#f3b13c"))
        gold.setColorAt(1, QColor("#c9651c"))
        p.fillPath(letters, gold)
        p.save()
        p.setClipPath(letters)
        p.setPen(QPen(QColor(70, 18, 20, 190), px / 16))
        p.drawLine(QPointF(box.left(), box.center().y() + px * .22), QPointF(box.right(), box.center().y() - px * .12))
        p.restore()
    else:
        p.fillPath(letters, QColor("#f0f0f0"))


# Buttons and cards: left, top, width and height as parts of the screen
PANELS = (.385, .115, .26, .17), (.36, .335, .285, .165), (.655, .115, .30, .14), (.655, .345, .24, .175), (.735, .80, .21, .10)


def film(seed=11):
    numbers = np.random.default_rng(seed)
    import cv2
    rough = numbers.integers(20, 210, (14, 24, 3), np.uint8)
    picture = cv2.resize(rough, (2000, 1160), interpolation=cv2.INTER_CUBIC)
    return QImage(picture.tobytes(), 2000, 1160, 6000, QImage.Format.Format_RGB888).copy()


def draw_behind(p, w, h, t, picture):
    """A hero that breathes in a slowly moving scene, panels behind some of the labels, and sparks."""
    p.drawImage(QRectF(0, 0, w, h), picture, QRectF(300 + 220 * math.sin(t * .3), 180 + 120 * math.cos(t * .25), 1280, 720))
    p.fillRect(QRectF(0, 0, w, h), QColor(12, 16, 34, 110))
    p.setPen(Qt.PenStyle.NoPen)
    grow = 1 + .015 * math.sin(t * 1.6)
    p.setBrush(QColor(150, 60, 70, 190))
    p.drawEllipse(QPointF(w * .30, h * .45), w * .055 * grow, h * .17 * grow)
    for x, y, wide, high in PANELS:
        p.setBrush(QColor(16, 22, 46, 170))
        p.drawRect(QRectF(w * x, h * y, w * wide, h * high))
    for i in range(16):
        p.fillRect(QRectF((i * 137 + t * (30 + 9 * i)) % w, h - (i * 71 + t * (60 + 13 * i)) % h, 4, 4), QColor("#ffd890"))


# ---- how well translations are placed ----

def _letters(item, text, width, height):
    """The box of the letters exactly as Moji paints them, without the outline."""
    picture = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
    picture.fill(0)
    painter = QPainter(picture)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    blend.paint_text(painter, replace(item, text=text, look=replace(item.look, outline=None, color=(255, 255, 255))), blend.overlay_font())
    painter.end()
    seen = np.frombuffer(picture.constBits().asstring(picture.sizeInBytes()), np.uint8).reshape(height, width, 4)[..., 3] > 90
    rows, columns = np.flatnonzero(seen.any(axis=1)), np.flatnonzero(seen.any(axis=0))
    return (int(columns[0]), int(rows[0]), int(columns[-1]) + 1, int(rows[-1]) + 1) if len(rows) else None


def visible(item, width, height):
    """(box of the letters, middle line, height of a tall letter, font size) of a placed translation."""
    box = _letters(item, item.text, width, height)
    if box is None:
        return None
    tall = _letters(item, "H", width, height)
    one_line = box[3] - box[1] < 1.6 * item.font_px and "\n" not in item.text
    middle = (tall[1] + tall[3]) / 2 if one_line and tall else (box[1] + box[3]) / 2
    return box, middle, tall[3] - tall[1] if tall else 0, item.font_px


def _overlap(a, b):
    return max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))


def placement(placed, labels, icons, panels=()) -> list:
    """Problems of the translations on the screen. `placed` has (label or None, *visible(item)), and `labels` is
    {text: (box of its letters, font size)}. Everything is in pixels."""
    problems = []
    for n, (key, box, middle, tall, px) in enumerate(placed):
        name = key or "?"
        if key:
            own, size = labels[key]
            sideways = min(abs(box[0] - own[0]), abs(box[2] - own[2]), abs(box[0] + box[2] - own[0] - own[2]) / 2)
            if sideways > NEAR:
                problems.append(("off its edge or center", name, round(sideways, 1)))
            if abs(middle - (own[1] + own[3]) / 2) > NEAR:
                problems.append(("off its middle line", name, round(middle - (own[1] + own[3]) / 2, 1)))
            if tall > own[3] - own[1] + 1 or px > size + 1:
                problems.append(("bigger than the original", name, round(max(tall - own[3] + own[1], px - size), 1)))
            for x0, y0, x1, y1 in panels:
                home = x0 < (own[0] + own[2]) / 2 < x1 and y0 < (own[1] + own[3]) / 2 < y1
                crosses = box[0] < x0 or box[1] < y0 or box[2] > x1 or box[3] > y1 if home else _overlap(box, (x0, y0, x1, y1)) > 2
                if crosses:
                    problems.append(("touches a button's edge", name, 0))
        others = [(k, r) for k, (r, _) in labels.items() if k != key] + [("an icon", r) for r in icons] + \
                 [(f"the translation of {k}", b) for k, b, *_ in placed[n + 1:]]
        for other, r in others:
            if _overlap((box[0] + 1, box[1] + 1, box[2] - 1, box[3] - 1), r) > 2:
                problems.append((f"touches {other}", name, 0))
    return problems


# ---- playing a menu or a recording without showing it ----

class MadeUp:
    """A menu from this file, with its truth."""

    def __init__(self, scene, w=1920, h=1080):
        self.language, self.labels = MENUS[scene]
        self.size, self.picture, self.started = (w, h), film(), time.perf_counter()
        self.truth = {l.text: ((lambda r: (r.left(), r.top(), r.right(), r.bottom()))(path(l, w, h).boundingRect()), round(l.px * h / 1080))
                      for l in self.labels}
        self.icons = [(lambda r: (r.left(), r.top(), r.right(), r.bottom()))(icon_rect(l, w, h)) for l in self.labels if l.icon]
        self.english = {l.text: l.english for l in self.labels}

    def frame(self, now):
        w, h = self.size
        image = QImage(w, h, QImage.Format.Format_RGB32)
        p = QPainter(image)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        draw_behind(p, w, h, now - self.started, self.picture)
        for l in self.labels:
            draw_label(p, l, w, h, now - self.started)
        p.end()
        return image.constBits().asstring(image.sizeInBytes())


class Recording:
    """A video file, played at its own speed. Nobody knows what its texts really say, so there is no truth."""

    def __init__(self, file, language, start=0.0):
        import cv2
        self.language, self.labels, self.truth, self.icons, self.english = language, [], {}, [], {}
        self.video = cv2.VideoCapture(file)
        self.fps = self.video.get(cv2.CAP_PROP_FPS) or 30
        self.size = int(self.video.get(cv2.CAP_PROP_FRAME_WIDTH)), int(self.video.get(cv2.CAP_PROP_FRAME_HEIGHT))
        self.length = self.video.get(cv2.CAP_PROP_FRAME_COUNT) / self.fps - start
        self.video.set(cv2.CAP_PROP_POS_MSEC, start * 1000)
        self.started, self.at, self.last = time.perf_counter(), -1, None

    def frame(self, now):
        import cv2
        while self.at < int((now - self.started) * self.fps) and self.video.grab():
            self.at += 1
            self.last = None
        if self.last is None:
            ok, picture = self.video.retrieve()
            self.last = cv2.cvtColor(picture, cv2.COLOR_BGR2BGRA).tobytes() if ok else self.last
        return self.last


class Misreads:
    """Moji's OCR, made as unreliable as it is with a game's own letters. In a real session ドゥームズデイ was also read as
    ドゥームステイ and ドゥームメディ, texts were missed now and then, and drawings were read as one or two letters."""

    def __init__(self, ocr, share, seed=1):
        self.ocr, self.share, self.random = ocr, share, random.Random(seed)

    def __getattr__(self, name):
        return getattr(self.ocr, name)

    def scan(self, image):
        result = []
        for p in self.ocr.scan(image) or []:
            text = p.full_text
            if self.random.random() < self.share:
                kind = self.random.random()
                if kind < 0.15:
                    continue
                places = [i for i, c in enumerate(text) if c.isalpha()]
                if places:
                    i = self.random.choice(places)
                    others = "영웅상점갤러리경기록" if "\uac00" <= text[i] <= "\ud7a3" else "ズデメディステイロコ" if "\u3040" <= text[i] <= "\u30ff" else "丹数新木大"
                    text = text[:i] + self.random.choice(others) + text[i + 1:]
                    words = list(p.words)
                    at = min(len(text[:i].replace(" ", "")), len(words) - 1)
                    if hasattr(words[at], "confidence"):  # measured with blurred menus: wrong letters had 0.6 to 0.97
                        words[at] = dataclasses.replace(words[at], confidence=self.random.uniform(0.6, 0.97))
                    p = dataclasses.replace(p, full_text=text, words=words)
            result.append(p)
        if result and self.random.random() < self.share:  # a drawing
            box = dataclasses.replace(result[0].box, center_x=0.3, center_y=0.42, width=0.05, height=0.04)
            sure = dict(confidence=0.7) if hasattr(result[0].words[0], "confidence") else {}
            word = dataclasses.replace(result[0].words[0], text="丹か", box=box, **sure)
            result.append(dataclasses.replace(result[0], full_text="丹か", words=[word], box=box))
        return result


def play(source, seconds, translator="pretend", misreads=0.0):
    """Runs Moji on it. Returns (when it started, [(time, placed items, screenshot)])."""
    from meikipop.config.config import config
    from meikipop.gui import translate_overlay
    from meikipop.ocr.providers.screenai import provider as screenai
    from meikipop.translate import engines, offline, worker as worker_module
    from tests.on_screen.check import KNOWN, Check
    from tests.on_screen.measure import letters
    for name, value in dict(translate_area="1", translate_display="inplace", translate_style="blend", offline_download="yes",
                            translate_engine=engines.Offline.NAME, translate_source_lang=source.language, translate_target_lang="en",
                            translate_enabled=True, always_show_mode_label=False).items():
        setattr(config, name, value)
    KNOWN.update({letters(text): english for text, english in source.english.items()})
    Check.set_up_translator(translator)
    w, h = source.size
    area = dict(left=0, top=0, width=w, height=h)
    worker_module.get_translate_area, worker_module.open_windows = lambda: area, lambda: ()
    state = SimpleNamespace(running=True, screenshot_trigger_event=threading.Event())
    worker = worker_module.TranslateWorker(state, SimpleNamespace(ocr_lock=threading.Lock(), ocr_backend=Misreads(screenai.ScreenAiOcr(), misreads) if misreads else screenai.ScreenAiOcr()))

    def grab(_):
        now = time.perf_counter()
        raw = source.frame(now)
        return worker_module.Frame(SimpleNamespace(raw=raw, bgra=raw, size=(w, h), width=w, height=h), now, (), area)
    worker._grab = grab
    seen = []

    def shown(_, blocks):
        nonlocal before
        real = [b for b in blocks if b.look and b.translated and not b.translated.startswith("⚠")]
        before = blend.arrange(real, 1.0, blend.overlay_font(), QRectF(0, 0, w, h), before)
        for item in before:
            block, item_rect = item.block, item.rect
            block.font_px = item.font_px
            if not block.spot.rect or block.spot.text != block.translated:
                spot = block.spot
                spot.text, spot.px, spot.fits, spot.drawn = block.translated, item.font_px, item.fits, tuple(blend.covered_area(item, 1.0))
                spot.rect = tuple(item_rect.getRect())
        frame = worker.shown_frame
        seen.append((time.perf_counter(), list(before), frame.shot.bgra if frame else None))
        for old in seen[:-40]:  # pictures take a lot of memory
            seen[seen.index(old)] = (*old[:2], None) if old[2] is not None and int(old[0]) % 3 else old
    before = []
    worker.signals.result.connect(shown)
    source.started = started = time.perf_counter()
    worker.start()
    loop = QEventLoop()
    QTimer.singleShot(round(seconds * 1000), loop.quit)
    loop.exec()
    state.running = False
    return started, seen


def as_drawn(seen):
    from tests.on_screen.measure import Drawn, Item

    def item(p):
        lines = p.block.lines
        over = min(r[0] for r in lines), min(r[1] for r in lines), max(r[2] for r in lines), max(r[3] for r in lines)
        return Item(p.block.original, p.block.translated, p.font_px, tuple(p.look.color), p.rect.getCoords(), over)
    return [Drawn(t, [item(p) for p in placed]) for t, placed, _ in seen]


def judge(source, started, seen, end):
    """The numbers for the results table."""
    from tests.on_screen.measure import in_place, letters, measure, same
    w, h = source.size
    texts = [dict(key=k, text=k, rect=r, slot="", growing=False, plain=False, covered=False) for k, (r, _) in source.truth.items()]
    drawn = as_drawn(seen)
    problems, appear, _ = measure([(started, texts)], drawn, end)
    kinds = Counter(p.kind for p in problems)
    items = drawn[-1].items if drawn else []
    right, wrong, looked_at = set(), {}, set()
    for (_, state, _), d in zip(seen, drawn):
        now = tuple((p.text, p.font_px, p.rect.getRect(), p.look.align) for p in state)
        if now in looked_at:
            continue
        looked_at.add(now)
        placed = []
        for p, item in zip(state, d.items):
            key = next((k for k, (r, _) in source.truth.items() if in_place(item.over, r)), None)
            if (box := visible(p, w, h)):
                placed.append((key, *box))
        for kind, name, value in placement(placed, source.truth, source.icons,
                                             [(x * w, y * h, (x + a) * w, (y + b) * h) for x, y, a, b in PANELS] if source.truth else ()):  # also what was only wrong for a moment
            wrong[kind, name] = max(value, wrong.get((kind, name), 0), key=abs)
    wrong = [(kind, name, value) for (kind, name), value in wrong.items()]
    for item in items:
        key = next((k for k, (r, _) in source.truth.items() if in_place(item.over, r)), None)
        if key and item.translated == source.english[key]:
            right.add(key)
    nothing = {i.translated for d in drawn for i in d.items if not any(in_place(i.over, r) for r, _ in source.truth.values())}
    # The share of the time after the first two seconds in which each text had its right translation
    moments = [t for t in np.arange(started + 2, end, .1)]
    shown = 0
    for t in moments:
        now = next((d for d in reversed(drawn) if d.t <= t), None)
        shown += sum(any(i.translated == source.english[k] and in_place(i.over, r) for i in now.items) for k, (r, _) in source.truth.items()) if now else 0
    return dict(labels=len(texts), translated=round(100 * shown / max(1, len(moments) * len(texts))), right_at_the_end=len(right),
                flickers=kinds["flicker"], changed=kinds["changed"], left_behind=kinds["left behind"], missing=kinds["missing"],
                off_edge=sum(k.startswith("off its edge") for k, *_ in wrong), off_middle=sum(k.startswith("off its middle") for k, *_ in wrong),
                bigger=sum(k.startswith("bigger") for k, *_ in wrong), touching=sum(k.startswith("touches") for k, *_ in wrong),
                pictures=len(nothing) if source.truth else None,  # translations of something that isn't a text
                appears=round(float(np.median([a[1] for a in appear])), 2) if appear else None,
                details=[f"{k}: {name} {v}" for k, name, v in wrong] +
                        [f"{p.kind} at {p.t - started:.1f} s: {p.text} ({p.detail})" for p in problems])


def save_picture(raw, size, placed, file, original=False):
    w, h = size
    image = QImage(raw, w, h, w * 4, QImage.Format.Format_RGB32).copy()
    if not original:
        p = QPainter(image)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        for item in placed:
            blend.paint_cover(p, item, 1.0)
        for item in placed:
            blend.paint_text(p, item, blend.overlay_font())
        p.end()
    image.save(str(file))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("scene", nargs="?", default="game_menu", choices=MENUS)
    parser.add_argument("--video")
    parser.add_argument("--language", default="ja", help="of the recording")
    parser.add_argument("--start", type=float, default=0, help="second of the recording")
    parser.add_argument("--seconds", type=float, default=16)
    parser.add_argument("--translator", default="pretend")
    parser.add_argument("--misreads", type=float, default=0, help="part of the labels that is read wrongly each time, such as 0.3")
    parser.add_argument("--save", default="now")
    args = parser.parse_args()
    app = QApplication([])
    source = Recording(args.video, args.language, args.start) if args.video else MadeUp(args.scene)
    started, seen = play(source, args.seconds, args.translator, args.misreads)
    result = judge(source, started, seen, time.perf_counter())
    output = Path(__file__).parents[2] / "dist" / "verify"
    output.mkdir(parents=True, exist_ok=True)
    name = f"game-{args.save}-{'recording' if args.video else args.scene}"
    (output / f"{name}.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    last = next((s for s in reversed(seen) if s[2]), None)
    if last:
        save_picture(last[2], source.size, last[1], output / f"{name}.png")
        save_picture(last[2], source.size, last[1], output / f"{name}-original.png", True)
    print(json.dumps(result, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
    sys.stdout.flush()
    os._exit(0)
