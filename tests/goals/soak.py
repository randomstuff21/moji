"""Translates for an hour without a break and watches the memory. Nothing is shown on the screen: the pictures are drawn
here, but the OCR, the translate worker, the overlay and the offline translator are the real ones.

    venv/Scripts/python -m tests.goals.soak                  one hour, writes dist/goals/soak.json
    ... --minutes 10                                         the shorter run that also counts since 25 December 2026
    ... --minutes 2                                          only to see that it works. It earns no points"""
import tests  # first: a temporary settings folder, and hands off the mouse

import argparse
import ctypes
import itertools
import json
import logging
import os
import statistics
import sys
import threading
import time
from ctypes import wintypes
from types import SimpleNamespace

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from PyQt6.QtCore import QEventLoop, QTimer
from PyQt6.QtWidgets import QApplication

from meikipop.config.config import config
from meikipop.gui import translate_overlay
from meikipop.ocr.providers.screenai import provider as screenai
from meikipop.translate import engines, offline, worker as worker_module
from meikipop.utils.logger import keep_own_output
from tests.goals.accuracy import FONTS, H, OUTPUT, W, art
from tests.goals.lines import GROUPS
from tests.goals.score import code_of_moji

WARM_UP = 10          # minutes until everything has been used once. In a run of 10 minutes 5, because the memory is full by then
MOST_GROWTH = 30      # MB that Moji or the translator may grow after that
SAMPLE_EVERY = 10     # seconds


def usage(pid):
    """(memory in MB that only this program uses, open handles)."""
    kernel, ps = ctypes.WinDLL("kernel32"), ctypes.WinDLL("psapi")

    class Memory(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD),
                    *((f"size{i}", ctypes.c_size_t) for i in range(8)), ("private", ctypes.c_size_t)]
    kernel.OpenProcess.restype = wintypes.HANDLE
    handle = wintypes.HANDLE(kernel.OpenProcess(0x1000 | 0x400, False, pid))
    memory, handles = Memory(), wintypes.DWORD()
    memory.cb = ctypes.sizeof(memory)
    ok = ps.GetProcessMemoryInfo(handle, ctypes.byref(memory), memory.cb)
    kernel.GetProcessHandleCount(handle, ctypes.byref(handles))
    kernel.CloseHandle(handle)
    return (memory.private / 2 ** 20 if ok else 0.0), handles.value


class Film:
    """Subtitles, menus and pages over a moving picture, with new text every few seconds."""

    def __init__(self):
        self.random = np.random.default_rng(3)
        self.back = np.asarray(art(self.random, 20, 150).resize((W * 2, H * 2)))
        self.lines = itertools.cycle([(g[0], t) for g in GROUPS for t, _ in g[3] if len(t) < 30])
        self.number, self.until, self.text = 0, 0.0, None

    def __call__(self, area):
        now = time.perf_counter()
        if now >= self.until:
            self.number += 1
            self.until = now + 2.5
            page = Image.new("RGBA", (area["width"], area["height"]))
            draw = ImageDraw.Draw(page)
            for i in range(12 if self.number % 5 == 0 else 1):
                language, line = next(self.lines)
                font = ImageFont.truetype(f"C:/Windows/Fonts/{FONTS[language]}", 30)
                x, y = (60 + i % 2 * 600, 60 + i // 2 * 100) if self.number % 5 == 0 else (200, 620)
                draw.text((x, y), f"{line}{self.number}", font=font, fill="white", stroke_width=3, stroke_fill="black")
            pixels = np.asarray(page)
            self.text = pixels[..., 3] > 127, pixels[..., 2::-1]
        x, y = int(300 + 250 * np.sin(now * .5)), int(200 + 150 * np.cos(now * .4))
        picture = np.zeros((area["height"], area["width"], 4), np.uint8)
        picture[..., :3] = self.back[y:y + area["height"], x:x + area["width"]]
        where, letters = self.text
        picture[..., :3][where] = letters[where]
        raw = picture.tobytes()
        shot = SimpleNamespace(raw=raw, bgra=raw, size=(area["width"], area["height"]), width=area["width"], height=area["height"])
        return worker_module.Frame(shot, now, ())


class Problems(logging.Handler):
    def __init__(self):
        super().__init__(logging.WARNING)
        self.errors, self.warnings = [], {}

    def emit(self, record):
        text = record.getMessage()[:200]
        if record.levelno >= logging.ERROR:
            self.errors.append(text)
        else:
            self.warnings[text] = self.warnings.get(text, 0) + 1


def growth(samples, key, minutes):
    """MB between the first and the last fifth of the time after the warm-up."""
    rows = [s for s in samples if s["minute"] >= (WARM_UP if minutes >= 4 * WARM_UP else minutes / 2)]
    part = max(1, len(rows) // 5)
    return round(statistics.median(s[key] for s in rows[-part:]) - statistics.median(s[key] for s in rows[:part]), 1) if rows else None


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--minutes", type=float, default=60)
    args = parser.parse_args()
    from tests.on_screen.check import Check
    OUTPUT.mkdir(parents=True, exist_ok=True)
    keep_own_output()
    code = code_of_moji()
    problems = Problems()
    logging.getLogger().addHandler(problems)
    app = QApplication([])
    for name, value in dict(translate_area="1", translate_display="inplace", translate_style="blend", offline_download="yes",
                            translate_engine=engines.Offline.NAME, translate_source_lang="auto", translate_target_lang="en",
                            translate_enabled=True, always_show_mode_label=False).items():
        setattr(config, name, value)
    Check.set_up_translator("balanced")
    area = dict(left=0, top=0, width=1280, height=720)
    worker_module.get_translate_area, worker_module.open_windows = lambda: area, lambda: ()
    state = SimpleNamespace(running=True, screenshot_trigger_event=threading.Event())
    worker = worker_module.TranslateWorker(state, SimpleNamespace(ocr_lock=threading.Lock(), ocr_backend=screenai.ScreenAiOcr()))
    worker._grab = Film()
    translate_overlay.TranslateController.register_hotkeys = lambda controller: None
    controller = translate_overlay.TranslateController(worker, state)
    shown = set()
    worker.signals.result.connect(lambda _, blocks: shown.update(b.translated for b in blocks))
    worker.start()
    samples, started, last, turn = [], time.perf_counter(), 0, 0
    while (minute := (time.perf_counter() - started) / 60) < args.minutes and worker.is_alive():
        loop = QEventLoop()
        QTimer.singleShot(SAMPLE_EVERY * 1000, loop.quit)
        loop.exec()
        mine, handles = usage(os.getpid())
        proc = offline.offline_translator._proc
        model = usage(proc.pid)[0] if proc else 0.0
        samples.append(dict(minute=round(minute, 2), moji=round(mine, 1), handles=handles, model=round(model, 1), new=len(shown) - last))
        last = len(shown)
        if minute // 5 > turn:  # as a user would: another look, and the texts are read afresh
            turn = minute // 5
            config.translate_style = "solid" if config.translate_style == "blend" else "blend"
            controller._after_change()
    result = dict(code=code, minutes=round((time.perf_counter() - started) / 60, 1), translations=len(shown), alive=worker.is_alive(),
                  still_translating=sum(s["new"] for s in samples[-6:]) > 0, moji_growth=growth(samples, "moji", args.minutes),
                  handles_growth=growth(samples, "handles", args.minutes), model_growth=growth(samples, "model", args.minutes),
                  errors=problems.errors[:20], warnings=problems.warnings, samples=samples)
    result["steady"] = bool(result["alive"] and result["still_translating"] and not problems.errors and
                            max(result["moji_growth"], result["model_growth"]) <= MOST_GROWTH and result["handles_growth"] <= 50)
    (OUTPUT / "soak.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "samples"}, ensure_ascii=False, indent=1))
    state.running = False
    offline.offline_translator.stop()


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
    sys.stdout.flush()
    os._exit(0)
