"""Plays the saved pictures of a round to Moji again, at the speed at which the game drew them. Nothing is shown on the screen and no
game runs, so the same second can be tried before and after a change.

    venv/Scripts/python -m tests.real.replay z-ja-103 --until 48

The reading, the watching thread and the measuring of colors are the real ones. The translator only waits as long as a real one next to a
busy graphics card, and the overlay's window isn't there. So this finds out what is slow in Moji itself. Whether v0.3.0 is good enough
is decided by the judge, with a real game."""
import tests  # first: a temporary settings folder, and hands off the mouse

import argparse
import json
import multiprocessing
import os
import re
import sys
import threading
import time
from multiprocessing import shared_memory
from pathlib import Path
from types import SimpleNamespace

if "--code" in sys.argv:  # another copy of Moji's source code, to compare with
    sys.path.insert(0, sys.argv[sys.argv.index("--code") + 1])
if "--steps" in sys.argv:
    os.environ["MOJI_TIMINGS"] = "1"

import cv2
import numpy as np

ROUNDS = Path(__file__).parents[2] / "dist" / "real"
SMALL = 2       # half the size is enough for finding out when something was gone
GONE = 0.6      # how much the place of a text still looks like before when the text is no longer there. 1: the same but for its colors
AT_MOST = 6     # seconds: what comes up later than that after a page turn isn't a part of that page


def feed(folder, start, until, memory, numbers, go):
    """A program of its own, like the game: puts each picture in the shared memory at the right moment."""
    from tests.real.recorder import load, pictures
    about = json.loads((Path(folder) / "about.json").read_text(encoding="utf-8"))
    began = about["steps"][0][0]
    room = shared_memory.SharedMemory(memory)
    frames = [f for f in load(Path(folder) / "game.pkl") if f[0] - began <= until]
    first = max((i for i, f in enumerate(frames) if f[1] and f[1][0] == "whole" and f[0] - began <= start), default=0)
    zero, n = None, 0
    for t, picture in pictures(frames[first:]):
        if t - began < start - 0.2:
            continue
        if zero is None:
            go.set()
            time.sleep(0.5)
            zero = time.perf_counter() - (t - began)
        wait = zero + t - began - time.perf_counter()
        if wait > 0:
            time.sleep(wait)
        at = n % 2
        np.ndarray(picture.shape, np.uint8, room.buf, at * picture.nbytes)[:] = picture
        numbers[0], numbers[1], numbers[2], n = at, n + 1, time.perf_counter(), n + 1
    numbers[1] = -1
    room.close()


class Capture:
    """What Moji takes for the picture of the game's window."""
    memory = numbers = size = None
    kept = []   # (time, small picture) of all that Moji could see

    def __init__(self, window=None, **_):
        self.last = 0

    def latest(self, rect=None):
        from meikipop.screenshot.window_capture import Shot
        w, h = self.size
        at, n, t = self.numbers[0], int(self.numbers[1]), self.numbers[2]
        if n <= self.last:
            return None
        self.last = n
        raw = bytes(self.memory.buf[int(at) * w * h * 4:(int(at) + 1) * w * h * 4])
        return Shot(raw, w, h, t)

    def close(self):
        pass


def watch_along(stop):
    """Notes every picture, also those that Moji missed."""
    last, (w, h) = 0, Capture.size
    while not stop.is_set():
        at, n, t = int(Capture.numbers[0]), int(Capture.numbers[1]), Capture.numbers[2]
        if n > last:
            last = n
            picture = np.ndarray((h, w, 4), np.uint8, Capture.memory.buf, at * w * h * 4)
            Capture.kept.append((t, cv2.resize(cv2.cvtColor(picture, cv2.COLOR_BGRA2GRAY), (w // SMALL, h // SMALL), interpolation=cv2.INTER_AREA)))
        time.sleep(0.002)


def translator(language):
    from meikipop.translate import offline
    from tests.real.reading import Official, compact
    english = Official(language).english

    def translate(url, text, *_, **__):
        time.sleep(0.25 + 0.011 * len(text))  # measured in the rounds with --load
        return (english.get(compact(text)) or ["Word " * max(1, len(text) // 3)])[0].strip()
    t = offline.offline_translator
    t._proc = SimpleNamespace(poll=lambda: None, terminate=lambda: None, wait=lambda *_: None)
    t._url, t._loaded, t.status, t.needs_download, t._translate_one = "pretend", "balanced", lambda: None, lambda: False, translate


def play(name, start, until):
    """[(time, {uid: (original, translated, its rect)})] of all that was shown."""
    from PyQt6.QtCore import QEventLoop, QRectF, QTimer
    from PyQt6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from meikipop.config.config import config
    from meikipop.gui import blend
    from meikipop.ocr.providers.screenai import provider as screenai
    from meikipop.translate import engines, worker as worker_module
    from meikipop.utils.open_windows import Window
    folder = ROUNDS / name
    about = json.loads((folder / "about.json").read_text(encoding="utf-8"))
    x0, y0, x1, y1 = about["inside"]
    w, h = x1 - x0, y1 - y0
    for key, value in dict(translate_area="window", translate_display="inplace", translate_style="blend", offline_download="yes",
                           translate_engine=engines.Offline.NAME, translate_source_lang=about["language"].split("_")[0], translate_target_lang="en",
                           translate_enabled=True, always_show_mode_label=False).items():
        setattr(config, key, value)
    translator(about["language"])
    memory = shared_memory.SharedMemory(create=True, size=w * h * 8)
    numbers, go = multiprocessing.Array("d", 3, lock=False), multiprocessing.Event()
    Capture.memory, Capture.numbers, Capture.size, Capture.kept = memory, numbers, (w, h), []
    area, window = dict(left=0, top=0, width=w, height=h), Window(1, (0, 0, w, h), "Game")
    game = SimpleNamespace(id=1, name="Game", title="Game", state=worker_module.windows_module.FOUND if hasattr(worker_module.windows_module, "FOUND") else "",
                           waits_for_game=False, area=lambda: area)
    worker_module.followed_window = game
    worker_module.window_capture.Capture = Capture
    worker_module.window_order.frame_of = lambda *_: (0, 0, w, h)
    worker_module.open_windows = lambda: (window,)
    ocr = screenai.ScreenAiOcr()
    state = SimpleNamespace(running=True, screenshot_trigger_event=threading.Event())
    worker = worker_module.TranslateWorker(state, SimpleNamespace(ocr_lock=threading.Lock(), ocr_backend=ocr))
    seen, placed = [], []

    def shown(_, blocks):
        nonlocal placed
        real = [b for b in blocks if b.look and b.translated]
        placed = blend.arrange(real, 1.0, blend.overlay_font(), QRectF(0, 0, w, h), placed)
        seen.append((time.perf_counter(), {b.uid: (b.original, b.translated, tuple(map(int, b.watched.rect if b.watched else (0, 0, 1, 1)))) for b in real}))
    worker.signals.result.connect(shown)
    feeder = multiprocessing.Process(target=feed, args=(str(folder), start, until, memory.name, numbers, go), daemon=True)
    feeder.start()
    go.wait(120)
    stop = threading.Event()
    also = threading.Thread(target=watch_along, args=(stop,), daemon=True)
    also.start()
    worker.start()
    loop = QEventLoop()
    timer = QTimer()
    timer.timeout.connect(lambda: numbers[1] == -1 and loop.quit())
    timer.start(50)
    loop.exec()
    state.running = False
    stop.set()
    also.join(2)
    worker.join(5)
    feeder.join(5)
    memory.close()
    memory.unlink()
    return seen, Capture.kept


def measure(seen, kept):
    """How long each translation stayed after its text was gone, and how long each new page took: ([seconds], [(seconds, texts, turned at)])."""
    times = [t for t, _ in kept]
    late, first, last_seen = [], {}, {}
    ends = [t for t, _ in seen[1:]] + [times[-1]]
    for (t, blocks), end in zip(seen, ends):
        for uid in blocks:
            first.setdefault(uid, (t, blocks[uid]))
            last_seen[uid] = end
    for uid, (t, (text, _, r)) in first.items():
        i = max(int(np.searchsorted(times, t)) - 1, 0)
        a, b, c, d = r[0] // SMALL, r[1] // SMALL, -(-r[2] // SMALL), -(-r[3] // SMALL)
        before = kept[i][1][b:d, a:c].astype(np.float32)
        if before.size < 20 or before.std() < 3:
            continue
        for at, picture in kept[i:]:
            if at > last_seen[uid]:
                break
            if float(cv2.matchTemplate(picture[b:d, a:c].astype(np.float32), before, cv2.TM_CCOEFF_NORMED)[0, 0]) < GONE:
                if last_seen[uid] < times[-1] - 0.3:
                    late.append((last_seen[uid] - at, text, at))
                break
    turns = []
    for (t, p), (_, q) in zip(kept[1:], kept):
        if float((cv2.absdiff(p, q) > 25).mean()) > 0.04:
            if turns and t - turns[-1] < 0.3:
                turns[-1] = t
            else:
                turns.append(t)
    pages = []
    for t, end in zip(turns, turns[1:] + [times[-1]]):
        new = [at for at, now in seen if t < at < min(end, t + AT_MOST) and any(first[u][0] == at for u in now)]
        if new:
            shown = next(now for at, now in reversed(seen) if at <= new[-1])
            pages.append((new[-1] - t, len(shown), t))
    return late, pages


def profile(worker):
    """Where the watching thread stands every 2 ms while it takes over a reading. Python's own profiler can't tell the threads apart."""
    from collections import Counter
    merge = worker._merge

    def measured(self, *args):
        me, lines, done, began, busy = threading.get_ident(), Counter(), threading.Event(), time.perf_counter(), time.thread_time()

        def look():
            while not done.wait(0.002):
                frame, way = sys._current_frames().get(me), []
                while frame and frame.f_code.co_name != "_merge":
                    way.append(f"{frame.f_code.co_name}:{frame.f_lineno}")
                    frame = frame.f_back
                if frame:
                    lines[f"_merge:{frame.f_lineno} " + " < ".join(way[::-1][:3])] += 1
        other = threading.Thread(target=look)
        other.start()
        try:
            return merge(self, *args)
        finally:
            took, busy = time.perf_counter() - began, time.thread_time() - busy
            done.set()
            other.join()
            if took > 0.05:
                print(f"PROFILE {took:.3f} s, of which it really worked {busy:.3f}", *lines.most_common(14), sep="\n   ")
    worker._merge = measured


def main():
    options = argparse.ArgumentParser()
    options.add_argument("name")
    options.add_argument("--start", type=float, default=0)
    options.add_argument("--until", type=float, default=48, help="seconds: after that comes the race")
    options.add_argument("--steps", action="store_true", help="also print what took long")
    options.add_argument("--list", action="store_true", help="also print what was shown on each page")
    options.add_argument("--code", help="the src folder of another version, to compare with")
    options.add_argument("--profile", action="store_true", help="also print what the watching thread does while it takes over a reading")
    o = options.parse_args()
    import meikipop.translate.worker as used
    print("code:", used.__file__)
    if o.profile:
        profile(used.TranslateWorker)
    seen, kept = play(o.name, o.start, o.until)
    late, pages = measure(seen, kept)
    zero = kept[0][0]
    waits = [s for s, *_ in late]
    print(f"\n{o.name}: old text stays {np.median(waits):.3f} s, longest {max(waits):.3f}, over 0.15 s: {sum(s > 0.15 for s in waits)} of {len(waits)}")
    big = [s for s, n, _ in pages if n > 7]
    if big:
        print(f"new pages: all {np.median([s for s, *_ in pages]):.2f} s, with more than 7 texts {np.median(big):.2f} s, longest {max(big):.2f}")
    print("  ", *(f"{s:.2f}/{n}" for s, n, _ in pages))
    for s, text, at in sorted(late, reverse=True)[:5]:
        print(f"   {s:.3f} s after {at - zero:.2f}: {text[:20]}")
    if o.list:
        for s, n, t in pages:
            now = next(now for at, now in reversed(seen) if at <= t + s)
            print(f"--- {t - zero:.2f}", *(f"{a[:24]} = {b[:30]}" for a, b, _ in now.values()), sep="\n   ")


if __name__ == "__main__":
    main()
