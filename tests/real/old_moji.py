"""Runs an older Moji (0.2.0, in a folder of its own) so that its translations can be recorded. It hides its overlay from every
recording, because it reads the whole screen and would read its own English otherwise. Here the overlay can be recorded, and
Moji gets the same picture as before in another way: each window by itself, put together in the order they lie in, without Moji's.

    python tests/real/old_moji.py <folder of the old version>"""
import importlib.util
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[2]
OLD = Path(sys.argv.pop(1)).resolve()
sys.path.insert(0, str(OLD / "src"))
os.environ["PYTHONPATH"] = str(OLD / "src")
spec = importlib.util.spec_from_file_location("window_capture", HERE / "src/meikipop/screenshot/window_capture.py")
window_capture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(window_capture)

import numpy as np
from meikipop.gui import translate_overlay
from meikipop.translate import worker

assert Path(worker.__file__).is_relative_to(OLD), "this isn't the old version"
translate_overlay.hide_from_screen_capture = lambda *a, **k: None
captures = {}


def grab(self, area):
    now = time.perf_counter()
    windows, seen = worker.open_windows(), []
    for w in windows:  # the front one first
        if w.rect[0] < area["left"] + area["width"] and w.rect[2] > area["left"] and w.rect[1] < area["top"] + area["height"] and \
                w.rect[3] > area["top"]:
            seen.append(w)
            if w.rect[0] <= area["left"] and w.rect[1] <= area["top"] and w.rect[2] >= area["left"] + area["width"] and \
                    w.rect[3] >= area["top"] + area["height"]:
                break
    picture = np.zeros((area["height"], area["width"], 4), np.uint8)
    for w in seen[::-1]:
        if w.id not in captures:
            try:
                captures[w.id] = [window_capture.Capture(window=w.id), None]
                captures[w.id][1] = captures[w.id][0].first(seconds=0.2)
            except window_capture.Failed:
                continue
        capture = captures[w.id]
        capture[1] = capture[0].latest() or capture[1]
        if capture[1] is None:
            continue
        part = np.frombuffer(capture[1].raw, np.uint8).reshape(capture[1].height, capture[1].width, 4)
        x, y = w.rect[0] - area["left"], w.rect[1] - area["top"]
        x0, y0 = max(0, x), max(0, y)
        part = part[y0 - y:, x0 - x:][:area["height"] - y0, :area["width"] - x0]
        picture[y0:y0 + part.shape[0], x0:x0 + part.shape[1]] = part
    for handle in [h for h in captures if h not in {w.id for w in windows}]:
        captures.pop(handle)[0].close()
    return worker.Frame(window_capture.Shot(picture.tobytes(), area["width"], area["height"], now), now, windows, area)


worker.TranslateWorker._grab = grab
from meikipop.main import main

main()
