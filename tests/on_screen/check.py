"""Checks what translate mode really shows on the screen. Windows only.

    venv/Scripts/python -m tests.on_screen.check                      all scenes, with a pretend translator
    ... captions still                                                only these scenes
    ... --runs 3                                                      each scene three times
    ... --translator balanced                                         the real offline translator, if it is downloaded
    ... --style solid                                                 the Solid Box style instead of Blend In
    ... --screen 1                                                    on this screen (default: the second one, if any)

It opens a test window on the screen (stage.py), draws a region around it and runs the real screenshots, OCR,
TranslateWorker and overlay on it. Every picture that the overlay paints is recorded, and measure.py compares that
with what the test window showed at the same moment. Only the region is captured. It never touches the mouse, the
keyboard, or the user's settings, and ignores what other windows do outside the region. For whole-screen translation
the test window fills the screen, so that nothing of the user's is captured.

The numbers and pictures of any problems are saved in dist/verify."""
import tests  # first: a temporary settings folder, and hands off the mouse

import argparse
import ctypes
import functools
import ctypes.wintypes
import hashlib
import json
import os
import queue
import subprocess
import sys
import threading
import time
import types
from pathlib import Path

if __name__ == "__main__":
    os.environ["QT_QPA_PLATFORM"] = "windows"  # the overlay is really shown

import cv2
import numpy as np
from PIL import Image
from PyQt6.QtCore import QEventLoop, Qt, QTimer
from PyQt6.QtGui import QImage, QPainter
from PyQt6.QtWidgets import QApplication

from meikipop.config.config import config
from meikipop.gui import translate_overlay
from meikipop.ocr.providers.screenai import provider as screenai
from meikipop.translate import engines, offline, worker as worker_module
from meikipop.utils.logger import keep_own_output
from meikipop.utils.open_windows import open_windows
from meikipop.utils.paths import paths
from tests.on_screen.measure import Drawn, Item, Limits, letters, measure, passed, summary

# scene: (what it shows, the longest that a translation may take to appear and to go away, in seconds)
SCENES = {
    "subtitles": ("subtitles over a film", Limits(1.0, 0.3)),
    "captions": ("a caption that grows word by word", Limits(1.0, 0.3)),
    "still": ("text that stays the same", Limits(1.2, 0.3)),
    "disappearing": ("text that disappears", Limits(1.2, 0.3)),
    "covered": ("another window or tab, and scrolling", Limits(2.0, 0.3)),
    "game": ("a menu, a countdown and typed dialogue", Limits(2.0, 0.3)),
    "korean": ("Korean: a page, subtitles over a video and a window on top", Limits(2.0, 0.3)),
    "korean_captions": ("Korean subtitles and a growing caption", Limits(1.0, 0.3)),
    "chinese": ("Chinese: the same as the Korean page", Limits(2.0, 0.3)),
    "chinese_captions": ("Chinese subtitles and a growing caption", Limits(1.0, 0.3)),
    "screen": ("whole-screen translation of a page with a video", Limits(2.0, 0.3)),
    "menu": ("a full-screen game menu with moving pictures behind it", Limits(2.0, 0.3)),
    "movie": ("full-screen subtitles in three languages, and a dialogue box", Limits(2.0, 0.3)),
    "many_labels": ("a full-screen menu with 36 labels that glow and sway", Limits(2.0, 0.3)),
    "scrolling": ("a page that is scrolled smoothly", Limits(2.0, 0.3)),
    "moving_window": ("a window with text that is dragged over a page", Limits(2.0, 0.3)),
}
OWN = {"custom": ("the scene from --scene-file", Limits(2.0, 0.3))}
STEPS = ("waits for a reading", "reading", "confirming", "waits to be sent", "in the queue", "translator", "drawing")
OUTPUT = Path(__file__).parents[2] / "dist" / "verify"
TOO_BUSY = 150      # a pause of this many milliseconds makes the numbers unfair
SAME_PICTURE = 6    # how far (0-255) the recording may be from a real screenshot, on average, where Moji draws

ENGLISH = {
    "今日はいい天気だから散歩に行こう": "It's such nice weather, let's go for a walk", "駅前の喫茶店で待っています": "I'm waiting at the café by the station",
    "昨日の約束を忘れたのか": "Did you forget yesterday's promise?", "ごめん、すっかり忘れていた": "Sorry, I completely forgot",
    "犯人はこの中にいる": "The culprit is in this room", "どうしてそんなことが言えるんだ": "How can you say such a thing?",
    "窓の鍵が開いていたからだ": "Because the window was unlocked", "明日の朝までに決めてくれ": "Decide by tomorrow morning",
    "みなさんこんにちは今日は新しい料理を紹介します": "Hello everyone, today I'd like to introduce a new dish",
    "まず野菜を細かく切ってください": "First, chop the vegetables into small pieces", "それから鍋に水を入れて火にかけます": "Then put water in the pot and heat it",
    "新しい図書館が来月開館します": "A new library opens next month", "週末は各地で雨の予報です": "Rain is expected this weekend",
    "市長が予算案を発表しました": "The mayor announced the budget", "地元の高校が優勝しました": "The local high school won",
    "電車の運賃が値上げされます": "Train fares are going up", "有名な作家の講演会を開催": "A talk by a famous writer",
    "海岸で清掃活動が行われた": "Volunteers cleaned the beach", "子ども向けの科学教室が人気": "Science classes for kids are popular",
    "冬の旅行におすすめの温泉": "The best hot springs for winter", "古い橋の修理が始まりました": "Repairs on the old bridge have begun",
    "秋の味覚を楽しむ祭りを開催": "A festival of autumn flavors", "駅ビルの工事が順調に進む": "Station building work is on schedule",
    "会員登録はこちらから": "Sign up here", "お問い合わせ窓口の案内": "How to contact us", "装備を変更する": "Change equipment",
    "持ち物を見る": "View items", "冒険を記録する": "Save your adventure", "北の森には魔物が出るらしい": "They say monsters roam the northern forest",
    "새로운 도서관이 다음 달에 문을 엽니다": "A new library opens next month", "주말에는 전국에 비가 내리겠습니다": "Rain is expected this weekend",
    "지역 고등학교가 대회에서 우승했습니다": "The local high school won", "회원 가입은 여기에서": "Sign up here", "자주 묻는 질문 보기": "Frequently asked questions",
    "오늘은 날씨가 좋으니까 산책하러 가자": "It's such nice weather, let's go for a walk", "역 앞 카페에서 기다리고 있을게요": "I'm waiting at the café by the station",
    "어제 한 약속을 벌써 잊어버렸어": "Did you forget yesterday's promise?", "미안해 완전히 잊고 있었어": "Sorry, I completely forgot",
    "여러분 안녕하세요 오늘은 새로운 요리를 소개하겠습니다": "Hello everyone, today I'd like to introduce a new dish",
    "新的图书馆下个月正式开放": "The new library opens next month", "周末全国各地都会下雨": "It will rain everywhere this weekend",
    "歷史博物館今天免費參觀": "The history museum is free today", "请在这里注册会员": "Please sign up here", "查看常见问题解答": "See common questions",
    "今天天气很好我们去散步吧": "The weather is nice today, let's take a walk", "我在车站前面的咖啡店等你": "I'll wait at the coffee shop by the station",
    "你忘记昨天的约定了吗": "Did you forget what we agreed yesterday?", "对不起我完全忘记了": "I'm sorry, I forgot all about it",
    "大家好今天我要介绍一道新菜": "Hello everyone, today I will show you a new dish",
    "対戦を始める": "Start a match",
    "練習場に入る": "Enter the practice range",
    "仲間を招待する": "Invite teammates",
    "英雄を選択する": "Choose a hero",
    "衣装を変更する": "Change outfit",
    "商店を開く": "Open the shop",
    "報酬を受け取る": "Claim rewards",
    "任務を確認する": "Check missions",
    "戦績を見る": "View match history",
    "順位表を見る": "View the rankings",
    "お知らせを読む": "Read the news",
    "友達の一覧": "Friends list",
    "倉庫を整理する": "Sort storage",
    "設定を変更する": "Change settings",
    "今日の任務を三回達成しよう": "Complete today's mission three times",
    "新しい季節の戦いが始まりました": "A new season of battles has begun",
    "期間限定の衣装が登場しました": "A limited-time outfit has arrived",
    "予約した仲間を待っています": "Waiting for the reserved teammates",
    "画面の明るさ": "Screen brightness",
    "音楽の音量": "Music volume",
    "効果音の大きさ": "Sound effect volume",
    "言葉の設定": "Language settings",
    "字幕を表示する": "Show subtitles",
    "操作方法の変更": "Change controls",
    "照準の感度": "Aim sensitivity",
    "振動を止める": "Turn off vibration",
    "画質を上げる": "Raise image quality",
    "影の品質": "Shadow quality",
    "垂直同期を使う": "Use vertical sync",
    "通信の状態": "Connection status",
    "初期設定に戻す": "Restore defaults",
    "変更を保存する": "Save changes",
    "色の見え方を調整できます": "You can adjust how colors look",
    "音声の会話を無効にします": "Turns off voice chat",
    "変更は再起動の後に反映されます": "Changes apply after a restart",
    "敵の輪郭の色を選べます": "You can choose the enemy outline color",
    "気をつけて行くんだぞ": "Be careful out there", "王様がお前を呼んでいる": "The king is calling for you",
}
KNOWN = {letters(japanese): english for japanese, english in ENGLISH.items()}


def pretend_translation(url, text, *args, **kwargs):
    """Always the same answer for the same text, after about as long as the real translator takes for a line. A text
    that was read wrongly gets another answer, as it would from a real one."""
    time.sleep(0.09)
    text = letters(text)
    if "残り時間" in text:
        return f"{''.join(c for c in text if c.isdigit())} seconds left"
    if text in KNOWN:
        return KNOWN[text]
    for japanese, english in KNOWN.items():
        if japanese.startswith(text):
            words = english.split()
            return " ".join(words[:max(1, len(words) * len(text) // len(japanese))])
    return f"(misread {hashlib.md5(text.encode()).hexdigest()[:4]})"


def is_ours(x, y, windows) -> bool:
    """Whether one of these windows is the front one at this point. Moji's own overlay doesn't count."""
    user = ctypes.windll.user32
    user.WindowFromPoint.argtypes, user.WindowFromPoint.restype = [ctypes.wintypes.POINT], ctypes.wintypes.HWND
    user.GetAncestor.argtypes, user.GetAncestor.restype = [ctypes.wintypes.HWND, ctypes.c_uint], ctypes.wintypes.HWND
    return user.GetAncestor(user.WindowFromPoint(ctypes.wintypes.POINT(x, y)), 2) in windows


class Record:
    """Everything that can be seen of Moji's overlays. There is one for each window that has texts in it."""

    def __init__(self):
        self.drawn, self.last, self.shown = [], None, []

    def note(self):
        layers = [o.last for o in self.shown if o.last and not o.cloaked]
        now = Drawn(time.perf_counter(), [item for d in layers for item in d.items])
        if layers:
            pixels = layers[0].picture
            for d in layers[1:]:
                if d.picture.shape == pixels.shape:
                    behind = pixels.astype(np.uint16) * (255 - d.picture[..., 3:].astype(np.uint16)) // 255
                    pixels = np.minimum(d.picture + behind, 255).astype(np.uint8)
            screens = [d for d in layers if d.screen is not None]
            now.picture, now.screen = pixels, max(screens, key=lambda d: d.t).screen if screens else None
        self.last = now
        self.drawn.append(now)


class Recorder(translate_overlay.InPlaceOverlay):
    """The real overlay, which also keeps every picture that it paints."""
    record = None
    frame = None

    def __init__(self):
        self.last, self.cloaked = None, False
        super().__init__()

    def _cloak(self, hidden):
        super()._cloak(hidden)
        if self.cloaked != hidden:
            self.cloaked = hidden
            self.record.note()

    def paintEvent(self, event):
        ratio = self.devicePixelRatioF()
        picture = QImage(round(self.width() * ratio), round(self.height() * ratio), QImage.Format.Format_ARGB32_Premultiplied)
        picture.setDevicePixelRatio(ratio)
        picture.fill(0)

        class Onto(QPainter):  # Moji paints into the picture, and the picture goes onto the screen
            def __init__(self, _):
                super().__init__(picture)
        translate_overlay.QPainter = Onto
        try:
            super().paintEvent(event)
        finally:
            translate_overlay.QPainter = QPainter
        painter = QPainter(self)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        painter.drawImage(0, 0, picture)
        painter.end()
        pixels = np.frombuffer(picture.constBits().asstring(picture.sizeInBytes()), np.uint8)
        self.last = Drawn(time.perf_counter(), self.items(), pixels.reshape(picture.height(), picture.width(), 4),
                          self.screenshot() if self.blocks else None)
        self.record.note()

    def screenshot(self):
        shot = self.frame(self.blocks)
        return None if shot is None else np.frombuffer(shot.raw, np.uint8).reshape(shot.height, shot.width, 4)

    def items(self):
        def item(block, size, rect, color):
            x0, y0, x1, y1 = (v / self.scale for v in rect.getCoords())
            lines = block.lines
            over = (min(r[0] for r in lines), min(r[1] for r in lines), max(r[2] for r in lines), max(r[3] for r in lines))
            return Item(block.original, block.translated, size, tuple(color), (x0, y0, x1, y1), over)
        if not self.blocks:
            return []
        return [item(p.block, p.font_px, p.rect, p.look.color) for p in self.placed] + \
            [item(b, size, rect, ()) for b, size, rect in self.boxes]

    def showEvent(self, event):
        super().showEvent(event)
        if self not in self.record.shown:
            self.record.shown.append(self)
        self.record.note()  # until it paints, Windows shows the picture from before

    def hideEvent(self, event):
        super().hideEvent(event)
        self.record.shown = [o for o in self.record.shown if o is not self]
        self.record.note()


class StepTimer:
    """When Moji read, asked for and got each text, to see which step takes how long."""

    def __init__(self, worker):
        self.reads, self.sure, self.asked, self.started, self.answered = [], [], [], [], []
        translator = offline.offline_translator
        merge, ask, one = worker._merge, worker._translate_all, translator._translate_one
        send = worker._translate_if_needed

        def merging(found, frame, moves):
            self.reads.append((time.perf_counter(), frame.taken_at, [letters(f.original) for f in found]))
            return merge(found, frame, moves)

        @functools.wraps(ask)  # the worker knows its jobs by their names
        def asking(texts, generation):
            self.asked += [(time.perf_counter(), letters(t)) for t in texts]
            return ask(texts, generation)

        def translating(url, text, *more):
            self.started.append((time.perf_counter(), letters(text)))
            answer = one(url, text, *more)
            self.answered.append((time.perf_counter(), letters(text)))
            return answer

        def sending():
            result = send()
            self.sure += [(time.perf_counter(), letters(b.original)) for b in worker.blocks if b.settled and not b.translated]
            return result
        worker._translate_if_needed = sending
        worker._merge, worker._translate_all, translator._translate_one = merging, asking, translating

    def steps(self, truth, appear):
        """One row for each text that appeared: its name and the seconds of each step (None: skipped, for example
        because the translation was still known)."""
        rows, seen, before = [], [], set()
        for t, texts in truth:
            now = {(x["key"], x["text"]) for x in texts if not x["covered"]}
            seen += [(t, text) for key, text in sorted(now - before)]
            before = now
        for text, seconds, _ in appear:
            t = next((s for s in seen if s[1] == text), None)
            if t is None:
                continue
            seen.remove(t)
            start, end, name = t[0], t[0] + seconds, letters(text)
            read = next(((taken, done) for done, taken, found in self.reads if taken >= start and name in found and done <= end), None)
            marks = [start, *(read or (None, None))]
            for events in (self.sure, self.asked, self.started, self.answered):
                marks.append(next((s for s, known in events if known == name and start <= s <= end), None))
            marks.append(end)
            rows.append((text, seconds, [None if a is None or b is None else b - a for a, b in zip(marks, marks[1:])]))
        return rows


def report_steps(rows):
    print("         seconds per step (median/longest):")
    for i, step in enumerate(STEPS):
        times = [r[2][i] for r in rows if r[2][i] is not None]
        if times:
            print(f"           {step:20} {np.median(times):.2f}/{max(times):.2f}  ({len(times)} texts)")


class Check:
    def __init__(self, screen, translator):
        self.app = QApplication([])
        self.app.setQuitOnLastWindowClosed(False)
        self.answers = queue.Queue()
        self.stage = subprocess.Popen([sys.executable, "-X", "utf8", "-m", "tests.on_screen.stage", str(screen)],
                                      cwd=Path(__file__).parents[2], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      stderr=open(OUTPUT / "test-window-messages.txt", "w", encoding="utf-8"),
                                      encoding="utf-8", bufsize=1)
        threading.Thread(target=self._listen, daemon=True).start()
        self.set_up_translator(translator)
        self.seen = threading.Event()  # cleared: Moji doesn't look at the screen, so its overlay can be photographed
        self.seen.set()
        state = types.SimpleNamespace(running=True, screenshot_trigger_event=threading.Event())
        self.worker = worker_module.TranslateWorker(
            state, types.SimpleNamespace(ocr_lock=threading.Lock(), ocr_backend=screenai.ScreenAiOcr()))
        grab = self.worker._grab

        def grab_when_allowed(area):
            self.seen.wait()
            return grab(area)
        self.worker._grab = grab_when_allowed
        translate_overlay.TranslateController.register_hotkeys = lambda controller: None  # leave the keyboard alone
        self.shots = {}  # blocks that were sent to the overlay -> the screenshot that they belong to
        self.overlay = Recorder.record = Record()
        Recorder.frame = staticmethod(self._shot_of)
        translate_overlay.InPlaceOverlay = Recorder  # a window in front of the page gets one of its own
        self.controller = translate_overlay.TranslateController(self.worker, state)
        self.worker.signals.result.connect(self._remember_shot, Qt.ConnectionType.DirectConnection)
        self.timer = StepTimer(self.worker)
        self.worker.start()
        self.wait_for("ready")

    def _remember_shot(self, area, blocks):
        """Called in Moji's watching thread, which may be at another screenshot by the time the overlay paints."""
        self.shots[tuple(map(id, blocks))] = blocks, self.worker.shown_frame.shot if self.worker.shown_frame else None
        while len(self.shots) > 20:
            self.shots.pop(next(iter(self.shots)))

    def _shot_of(self, blocks):
        """The blocks of one window are only a part of what was sent."""
        ids = set(map(id, blocks))
        return next((shot for sent, (_, shot) in reversed(list(self.shots.items())) if ids <= set(sent)), None)

    @staticmethod
    def set_up_translator(level):
        translator = offline.offline_translator
        config.offline_quality = "" if level == "pretend" else level
        if level == "pretend":
            translator._proc = types.SimpleNamespace(poll=lambda: None, terminate=lambda: None, wait=lambda *_: None)
            translator._url, translator._loaded = "pretend", "balanced"
            translator.status = lambda: None
            translator.needs_download = lambda: False
            translator._translate_one = pretend_translation
            return
        # The user's downloaded files are only read. The log goes to the temporary folder.
        real = Path(os.environ["LOCALAPPDATA"]) / "meikipop" / "offline_translator"
        server = next((real / f"engine-{offline.ENGINE_TAG}").rglob("llama-server.exe"), None)
        model = real / offline.MODELS[level].file["name"]
        if not server or not model.exists():
            sys.exit(f"The offline translator '{level}' isn't downloaded on this PC.")
        os.makedirs(offline.BASE_DIR, exist_ok=True)
        translator._server_path = lambda: str(server)
        translator._model_path = lambda _: str(model)
        translator._install = lambda: None  # never download or tidy up anything
        while (message := translator.status()) is not None:
            if translator._error:
                sys.exit(message)
            time.sleep(0.1)
        translator.translate_many(["テスト"], "English")

    # ---- the test windows ----

    def _listen(self):
        for line in self.stage.stdout:
            self.answers.put(json.loads(line))
        self.answers.put({"ended": True})

    def order(self, line):
        self.stage.stdin.write(line + "\n")
        self.stage.stdin.flush()

    def pump(self, seconds):
        """Let Moji's windows work."""
        loop = QEventLoop()
        QTimer.singleShot(round(seconds * 1000), Qt.TimerType.PreciseTimer, loop.quit)
        loop.exec()

    def wait_for(self, name, truth=None, seconds=60.0):
        end = time.perf_counter() + seconds
        while time.perf_counter() < end:
            try:
                answer = self.answers.get_nowait()
            except queue.Empty:
                self.pump(0.02)
                continue
            if "texts" in answer and truth is not None:
                truth.append((answer["t"], answer["texts"]))
            if name in answer:
                return answer
            if "ended" in answer:
                break
        raise RuntimeError(f"the test window closed or didn't answer. See {OUTPUT / 'test-window-messages.txt'}")

    # ---- one scene ----

    def play(self, scene):
        config.translate_enabled = False
        self.controller._after_change()
        self.pump(0.4)
        self.worker.cache.clear()  # nothing may be known from an earlier scene or run, or a new menu would be quick for free
        for memory in ("remembered", "styles"):
            getattr(self.worker, memory, {}).clear()
        if saved := getattr(worker_module, "remembered_translations", None):
            saved.clear()
        self.order(f"prepare {scene}")
        ready = self.wait_for("area")
        area, windows = ready["area"], set(ready["windows"])
        config.translate_region = ",".join(str(area[k]) for k in ("left", "top", "width", "height"))
        config.translate_area = self.number_of(area) if ready["full_screen"] else "region"
        config.translate_source_lang = ready["language"]
        config.translate_enabled = True
        self.controller._after_change()
        self.pump(1)
        self.overlay.drawn = []
        truth, disturbed, slow = [], set(), [0.0]
        last = [time.perf_counter()]

        def look_around():
            """Notifications and other windows on top would spoil the result, and so would a PC that is too busy."""
            now = time.perf_counter()
            slow[0], last[0] = max(slow[0], now - last[0] - 0.05), now
            for w in open_windows():
                if w.id in windows:
                    break
                if w.rect[0] < area["left"] + area["width"] and w.rect[2] > area["left"] and \
                        w.rect[1] < area["top"] + area["height"] and w.rect[3] > area["top"]:
                    disturbed.add(w.title or "a window without a title")
            # The list above leaves out some parts of Windows itself, such as the taskbar's previews
            for x in range(1, 12):
                for y in range(1, 8):
                    if not is_ours(area["left"] + area["width"] * x // 12, area["top"] + area["height"] * y // 8, windows):
                        disturbed.add("a part of Windows, such as a taskbar preview")
        timer = QTimer(timerType=Qt.TimerType.PreciseTimer, interval=50)
        timer.timeout.connect(look_around)
        timer.start()
        photo = []
        if scene in ("still", "screen"):
            def compare():
                photo.append(self.compare_with_screen(area))
                last[0] = time.perf_counter()  # that pause was this check's own
            QTimer.singleShot(9000 if scene == "still" else 3500, compare)
        self.order("play")
        end = self.wait_for("done", truth)["done"]
        timer.stop()
        drawn, self.overlay.drawn = self.overlay.drawn, []
        return truth, drawn, end, dict(disturbed=sorted(disturbed), slowest_ms=round(slow[0] * 1000), photo=photo)

    @staticmethod
    def number_of(area):
        """The number of the screen that the test window fills."""
        with worker_module.mss.MSS() as camera:
            for i, screen in enumerate(camera.monitors):
                if i and all(screen[k] == area[k] for k in area):
                    return str(i)
        raise RuntimeError("the test window doesn't fill the screen, so other windows would be read too")

    def compare_with_screen(self, area):
        """Is the recording really what can be seen? Moji hides its overlay from screenshots. So stop Moji from
        looking, make the overlay visible to screenshots for a moment, and compare the two. Returns the average
        difference in color (0-255) where Moji has drawn something, or None if it couldn't be compared."""
        overlays = list(self.overlay.shown)
        self.seen.clear()
        try:
            time.sleep(0.1)
            with worker_module.mss.MSS() as camera:
                def photograph():
                    shot = camera.grab(area)
                    return np.frombuffer(shot.raw, np.uint8).reshape(shot.height, shot.width, 4)[..., :3].astype(np.float32)
                before = photograph()
                for overlay in overlays:
                    ctypes.windll.user32.SetWindowDisplayAffinity(int(overlay.winId()), 0)
                time.sleep(0.1)
                real = photograph()
            picture = self.overlay.last.picture if self.overlay.last else None
            if picture is None or picture.shape[:2] != before.shape[:2]:
                return None
            alpha = picture[..., 3:].astype(np.float32) / 255
            solid = alpha[..., 0] > 0.98  # elsewhere the moving film may have changed between the two
            expected = picture[..., :3] + before * (1 - alpha)
            return round(float(np.abs(expected - real)[solid].mean()), 1) if solid.any() else None
        finally:
            for overlay in overlays:
                translate_overlay.hide_from_screen_capture(overlay)
            time.sleep(0.1)
            self.seen.set()

    def close(self):
        self.worker.shared_state.running = False
        self.controller.hide_all()
        self.seen.set()
        self.stage.stdin.close()
        try:
            self.stage.wait(5)
        except subprocess.TimeoutExpired:
            self.stage.kill()
        offline.offline_translator.stop()


def save_picture(drawn, name):
    """What the user saw: the test window with the translations on top."""
    if drawn is None or drawn.picture is None or drawn.screen is None:
        return
    behind = drawn.screen
    if behind.shape != drawn.picture.shape:
        return
    alpha = drawn.picture[..., 3:].astype(np.float32) / 255
    both = np.clip(drawn.picture[..., :3] + behind[..., :3] * (1 - alpha), 0, 255).astype(np.uint8)
    Image.fromarray(both[..., ::-1]).save(OUTPUT / name)


def _brightness(color):
    """Relative luminance (0-1) as the accessibility rules for web pages define it."""
    c = np.asarray(color, float) / 255
    c = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    return float(c @ [0.2126, 0.7152, 0.0722])


def readable(drawn):
    """Every translation that was shown: (translation, contrast with what touches its letters, font size, whether another one
    lies on it). 4.5 is the contrast that the accessibility rules ask for."""
    found = {}
    for d in drawn:
        if d.picture is None or d.screen is None or d.screen.shape != d.picture.shape:
            continue
        for i, item in enumerate(d.items):
            if not item.color or (item.translated, item.place) in found:
                continue
            x0, y0, x1, y1 = (max(0, round(v)) for v in item.place)
            over, under = d.picture[y0:y1, x0:x1].astype(np.float32), d.screen[y0:y1, x0:x1, :3]
            if not over.size:
                continue
            seen = (over[..., :3] + under * (1 - over[..., 3:] / 255))[..., ::-1]
            color = np.array(item.color[:3], float)
            away = np.abs(seen - color).max(axis=2)
            reach = 2 * max(2, round(item.size * 0.1)) + 1  # what touches the letters: their outline, or what is behind them
            touches = cv2.dilate((away < 30).astype(np.uint8), np.ones((reach, reach), np.uint8)) > 0
            behind = seen[touches & (away > 60)]
            back = np.median(behind, axis=0) if len(behind) else color
            a, b = sorted((_brightness(color), _brightness(back)))
            lies_on = any(j != i and min(o.place[2], x1) - max(o.place[0], x0) > 4 and
                          min(o.place[3], y1) - max(o.place[1], y0) > 0.3 * (y1 - y0) for j, o in enumerate(d.items))
            found[item.translated, item.place] = (item.translated, round((b + 0.05) / (a + 0.05), 1), item.size, lies_on)
    return list(found.values())


def report(name, run, result, problems, notes, trusted):
    verdict = "PASS" if passed(result) else "FAIL"
    if not trusted:
        verdict = "UNSURE"
    times = ["  none " if v[0] is None else f"{v[0]:.2f}/{v[1]:.2f}" for v in (result["appear"], result["vanish"])]
    print(f"{verdict:6} {name:13}{run:>3}{result['flickers']:>9}{result['changed']:>9}{result['left_behind']:>9}"
          f"{result['missing']:>9}{result['late']:>6}   {times[0]:>10}   {times[1]:>10}   {result['texts']:>4}")
    for line in problems + notes:
        print(f"         {line}")
    sys.stdout.flush()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("scenes", nargs="*", metavar="scene", help=", ".join(SCENES))
    parser.add_argument("--texts", help="a JSON file with other texts, see _use_other_texts in stage.py")
    parser.add_argument("--vary", type=int, default=0, metavar="N", help="other fonts, sizes, places and film (any number)")
    parser.add_argument("--scene-file", help="a Python file with a scene of your own, played as the scene 'custom'")
    parser.add_argument("--save", default="results.json", help="the name of the file with the results")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--screen", type=int, default=0)
    parser.add_argument("--translator", default="pretend", choices=["pretend", *offline.MODELS])
    parser.add_argument("--steps", action="store_true", help="also show how long each step takes")
    parser.add_argument("--style", default="blend", choices=["blend", "solid"])
    args = parser.parse_args()
    if unknown := [s for s in args.scenes if s not in {**SCENES, **OWN}]:
        parser.error(f"unknown scene {unknown[0]}. Choose from: {', '.join(SCENES)}")
    if sys.platform != "win32":
        sys.exit("This check only works on Windows.")
    if not paths.is_test_folder:
        sys.exit("Stopped: this would have used the real settings.")
    if not screenai.find_resources():
        sys.exit("Chrome Screen AI isn't in ~/.config/screen_ai, and this check never downloads anything.")
    for name, value in dict(
            translate_enabled=False, translate_area="region", translate_display="inplace", translate_style=args.style,
            translate_engine=engines.Offline.NAME, offline_download="yes", translate_source_lang="ja",
            translate_target_lang="en", ocr_provider=screenai.ScreenAiOcr.NAME, always_show_mode_label=False).items():
        setattr(config, name, value)

    if "custom" in args.scenes and not args.scene_file:
        parser.error("the scene 'custom' needs --scene-file")
    os.environ["MOJI_STAGE_OPTIONS"] = json.dumps(dict(
        texts=args.texts and os.path.abspath(args.texts), vary=args.vary, scene=args.scene_file and os.path.abspath(args.scene_file)))

    OUTPUT.mkdir(parents=True, exist_ok=True)
    for scene in args.scenes or SCENES:  # the pictures of the last time
        for old in (*OUTPUT.glob(f"{scene}-[0-9]*.png"), OUTPUT / args.save):
            old.unlink(missing_ok=True)
    keep_own_output()  # as Moji does: some OCR engines cut off the output while they read
    check, results = Check(args.screen, args.translator), []
    print(f"translator: {args.translator}, style: {args.style}. Times in seconds: median/longest.\n"
          f"{'':7}{'scene':13}{'run':>3}{'flickers':>9}{'changed':>9}{'leftover':>9}{'missing':>9}{'late':>6}"
          f"   {'appears':>10}   {'goes away':>10}   texts")
    try:
        for run in range(1, args.runs + 1):
            for scene in args.scenes or SCENES:
                for attempt in range(3):
                    truth, drawn, end, notes = check.play(scene)
                    if not notes["disturbed"] and notes["slowest_ms"] <= TOO_BUSY:
                        break
                limits = {**SCENES, **OWN}[scene][1]
                problems, appear, vanish = measure(truth, drawn, end)
                result = summary(problems, appear, vanish, limits)
                start = truth[0][0] if truth else end
                told = [f"{p.kind} at {p.t - start:.2f} s for {p.seconds * 1000:.0f} ms: {p.text} ({p.detail})" for p in problems]
                told += [f"late: {text} took {s:.2f} s to appear ({what})" for text, s, what in appear if s > limits.appear]
                told += [f"left behind for {s:.2f} s: {text}" for text, s in vanish if s > limits.vanish]
                doubts = []
                if notes["disturbed"]:
                    doubts.append(f"not a fair test: another window was on top ({', '.join(notes['disturbed'])})")
                if notes["slowest_ms"] > TOO_BUSY:
                    doubts.append(f"not a fair test: this PC was too busy (a pause of {notes['slowest_ms']} ms)")
                for photo in notes["photo"]:
                    if photo is None or photo > SAME_PICTURE:
                        doubts.append(f"the recording can't be trusted: it isn't what the screen shows (difference {photo})")
                for n, p in enumerate(problems[:6]):
                    near = [d for d in drawn if p.t - 0.3 <= d.t <= p.t + p.seconds + 0.05 and d.picture is not None][-4:]
                    for m, d in enumerate(near):
                        save_picture(d, f"{scene}-{run}-problem{n + 1}-{m + 1}.png")
                fullest = next((d for d in reversed(drawn) if len(d.items) == max(len(x.items) for x in drawn)), None)
                save_picture(fullest, f"{scene}-{run}.png")
                report(scene, run, result, told, doubts, not doubts)
                steps = check.timer.steps(truth, appear)
                if args.steps:
                    report_steps(steps)
                results.append(dict(scene=scene, run=run, **result, steps=steps, problems=told, doubts=doubts,
                                    delays=[(text, round(d.since - start, 3), round(s, 3), what)
                                            for d in appear for text, s, what in [d]],
                                    found=[(p.kind, round(p.t - start, 3), round(p.seconds, 3), p.text) for p in problems],
                                    readable=readable(drawn),
                                    screen_difference=notes["photo"], slowest_ms=notes["slowest_ms"]))
    finally:  # what was measured is saved even if a scene broke off
        good = bool(results) and all(passed(r) and not r["doubts"] for r in results)
        (OUTPUT / args.save).write_text(json.dumps(
            dict(translator=args.translator, style=args.style, passed=good, results=results), ensure_ascii=False, indent=1), encoding="utf-8")
        check.close()
    print(f"\n{'PASS' if good else 'FAIL'}. Details and pictures: {OUTPUT}")
    return 0 if good else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    code = main()
    sys.stdout.flush()
    os.dup2(os.open(os.devnull, os.O_WRONLY), 2)  # Qt complains about the threads that are still running
    os._exit(code)  # Moji's threads and the OCR library don't always stop by themselves
