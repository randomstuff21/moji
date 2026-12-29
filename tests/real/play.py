"""Plays one round of a real game next to the real Moji and records everything, for judge.py.

    venv/Scripts/python -m tests.real.play --language zh_CN --moji dist/latest/Moji.exe --seed 1
    ... --moji source            the code in this folder        ... --moji old:<folder>   version 0.2.0
    ... --moji none              only the game, to compare the frames and to see which text is where
    ... --whole-screen           as the Game preset of 0.2.0 did

It uses the second screen only, never the real mouse, keyboard or settings, and shows a plain background there first, so nothing
of the user's is recorded. One round takes about a minute. See docs/TRANSLATE_MODE.md, "The real tests"."""
import argparse
import ctypes
import json
import os
import random
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

ctypes.windll.shcore.SetProcessDpiAwareness(2)

import mss

from meikipop.translate.engines import Offline
from meikipop.utils import followed_window
from tests import start_safely
from tests.real.game import Game, to_front

ROOT = Path(__file__).parents[2]
OUTPUT = ROOT / "dist" / "real"
REAL_MODELS = Path(os.environ["LOCALAPPDATA"]) / "meikipop" / "offline_translator"
SOURCE = {"zh_CN": "zh", "ja": "ja", "ko": "ko", "en": "ja"}


class Helper:
    """A program of the test that gets orders and answers in lines."""

    def __init__(self, *command):
        self.process = subprocess.Popen([sys.executable, "-X", "utf8", "-m", *map(str, command)], cwd=ROOT, stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, encoding="utf-8", bufsize=1)
        self.lines, self.new = [], threading.Condition()
        threading.Thread(target=self._listen, daemon=True).start()
        self.wait_for("ready")

    def _listen(self):
        for line in self.process.stdout:
            with self.new:
                self.lines.append(line)
                self.new.notify_all()

    def wait_for(self, word, seconds=60):
        with self.new:
            if not self.new.wait_for(lambda: any(word in line for line in self.lines), seconds):
                raise RuntimeError(f"{self.process.args[4:]} didn't answer")

    def order(self, **what):
        self.process.stdin.write(json.dumps(what) + "\n")

    def end(self):
        self.process.stdin.close()
        self.process.wait(120)


def second_screen(number):
    with mss.MSS() as screens:
        if len(screens.monitors) <= number:
            sys.exit(f"There is no screen {number}.")
        return screens.monitors[number]


def monitor_at(x, y):
    user = ctypes.WinDLL("user32")
    user.MonitorFromPoint.restype, user.MonitorFromPoint.argtypes = ctypes.c_void_p, [ctypes.c_longlong, ctypes.c_uint]
    return user.MonitorFromPoint((y & 0xFFFFFFFF) << 32 | (x & 0xFFFFFFFF), 2)


def taskbar_at(monitor):
    """The taskbar of this monitor, or None. One that hides by itself comes up over the game while an app wants attention."""
    user = ctypes.WinDLL("user32")
    user.FindWindowExW.restype, user.FindWindowExW.argtypes = ctypes.c_void_p, [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_wchar_p]
    user.MonitorFromWindow.restype, user.MonitorFromWindow.argtypes = ctypes.c_void_p, [ctypes.c_void_p, ctypes.c_uint]
    for kind in ("Shell_TrayWnd", "Shell_SecondaryTrayWnd"):
        bar = None
        while bar := user.FindWindowExW(None, bar, kind, None):
            if user.MonitorFromWindow(bar, 2) == monitor:
                return bar
    return None


def link_models(folder):
    """The translator that this PC has. Links to its files, so nothing is copied and the user's own can't be changed or deleted."""
    target = Path(folder) / "offline_translator"
    for file in REAL_MODELS.rglob("*"):
        if file.is_file() and file.suffix != ".log" and not file.name.endswith(".part"):
            (target / file.relative_to(REAL_MODELS)).parent.mkdir(parents=True, exist_ok=True)
            os.link(file, target / file.relative_to(REAL_MODELS))


def overlay_of(pids):
    """Moji's window with the translations: the largest one that lets clicks through."""
    from ctypes import wintypes
    user, found = followed_window._load(), []

    def look(handle, _):
        if followed_window._process(handle) in pids and user.GetWindowLongW(handle, -20) & 0x20 and user.IsWindowVisible(handle):
            rect = wintypes.RECT()
            ctypes.windll.user32.GetWindowRect(ctypes.c_void_p(handle), ctypes.byref(rect))
            found.append(((rect.right - rect.left) * (rect.bottom - rect.top), handle))
        return True
    user.EnumWindows(ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)(look), None)
    size, handle = max(found, default=(0, None))
    return handle if size > 200_000 else None


class Watcher(threading.Thread):
    """Where the game's and Moji's windows are, all the time."""

    def __init__(self, windows):
        super().__init__(daemon=True)
        self.windows, self.seen, self.running = windows, [], True

    def run(self):
        from ctypes import wintypes
        last = {}
        while self.running:
            for name, handle in self.windows.items():
                rect, corner = wintypes.RECT(), wintypes.POINT()
                ctypes.windll.user32.GetClientRect(ctypes.c_void_p(handle), ctypes.byref(rect))
                ctypes.windll.user32.ClientToScreen(ctypes.c_void_p(handle), ctypes.byref(corner))
                seen = bool(ctypes.windll.user32.IsWindowVisible(ctypes.c_void_p(handle))) and not followed_window._is_cloaked(handle)
                place = corner.x, corner.y, corner.x + rect.right, corner.y + rect.bottom, seen
                if last.get(name) != place:
                    last[name] = place
                    self.seen.append((time.perf_counter(), name, place))
            time.sleep(0.002)


def part_of(game, screen):
    """The inside of the game's window, in pixels of a picture of that window."""
    from ctypes import wintypes
    frame = wintypes.RECT()
    ctypes.WinDLL("dwmapi").DwmGetWindowAttribute(ctypes.c_void_p(game.id), 9, ctypes.byref(frame), 16)
    a = game.area()
    return a["left"] - frame.left, a["top"] - frame.top, a["left"] - frame.left + a["width"], a["top"] - frame.top + a["height"]


class Round:
    """What happens in one round. Everything that could matter differs a little from round to round."""

    def __init__(self, game, desk, screen, seed, folder):
        self.game, self.desk, self.screen, self.random, self.steps, self.folder = game, desk, screen, random.Random(seed), [], folder

    def step(self, name, seconds):
        self.steps.append((time.perf_counter(), name))
        time.sleep(seconds)

    def front(self, seconds):
        self.steps.append((time.perf_counter(), "the game comes to the front"))
        to_front(self.game.id)
        time.sleep(seconds)

    def keys(self, name, *keys, stay=2.5):
        self.steps.append((time.perf_counter(), name))
        self.game.press(*keys)
        time.sleep(stay)

    def pages(self):
        """New pages, tabs that leave a part of the page as it is, and pages that were there before."""
        self.step("main menu", 2.5)
        self.keys("options", "down", "enter")
        for i in range(self.random.randint(2, 3)):
            self.keys("options tab", "down")
        self.keys("back to the main menu", "escape", stay=1.5)
        self.keys("options again", "down", "enter", stay=1.5)
        self.keys("back to the main menu", "escape", stay=1.2)

    def many_changes(self):
        """Ten pages quickly one after the other."""
        self.keys("help", "down", "right", "enter")
        for i in range(10):
            self.keys("quick", "down", stay=self.random.uniform(0.12, 0.45))
        self.step("after ten quick changes", 2.5)

    def windows(self):
        """Other windows over the game."""
        a = self.game.area()
        x, y, w, h = a["left"], a["top"], a["width"], a["height"]
        vary = self.random.uniform
        half = [round(x + w * vary(0.35, 0.55)), round(y + h * vary(0.05, 0.3)), round(w * vary(0.35, 0.44)), round(h * vary(0.45, 0.6))]
        self.desk.order(do="open", name="browser", rect=half, picture=str(self.folder / "browser.png"))
        self.step("a window opens over half of the game", 1.3)
        self.desk.order(do="drag", name="browser", start=half[:2], end=[round(x + w * vary(0, 0.15)), round(y + h * vary(0, 0.3))], seconds=vary(0.6, 1.2))
        self.step("it is dragged", 1.6)
        self.front(0.8)
        self.desk.order(do="front", name="browser")
        self.step("the window comes to the front", 0.8)
        for i in range(2):  # as with Alt+Tab
            self.front(vary(0.2, 0.5))
            self.desk.order(do="front", name="browser")
            self.step("the window comes to the front", vary(0.2, 0.5))
        self.desk.order(do="minimize", name="browser")
        self.step("it is minimized", 0.8)
        self.desk.order(do="restore", name="browser")
        self.step("it is back", 0.8)
        self.desk.order(do="open", name="whole", rect=[x - 5, y - 30, w + 10, h + 40], title="Another page - Browser",
                        picture=str(self.folder / "whole.png"))
        self.step("a window covers all of the game", 0.9)
        self.desk.order(do="close", name="whole")
        self.step("it is closed", 0.6)
        self.desk.order(do="close", name="browser")
        self.step("the other one too", 0.9)

    def moved(self):
        """The game's own window is dragged, minimized and opened again."""
        a = self.game.area()
        dx, dy = part_of(self.game, self.screen)[:2]
        x, y = a["left"] - dx, a["top"] - dy
        room = self.screen["left"] + self.screen["width"] - a["left"] - a["width"], self.screen["top"] + self.screen["height"] - a["top"] - a["height"]
        if min(room) > 10:
            end = x + min(room[0] - 4, 160), y + min(room[1] - 4, 60)
            self.steps.append((time.perf_counter(), "the game's window is dragged"))
            began = time.perf_counter()
            while (part := min(1.0, (time.perf_counter() - began) / 0.8)) and (part < 1):
                self.game.move(x + (end[0] - x) * part, y + (end[1] - y) * part)
                time.sleep(0.008)
            self.game.move(*end)
            time.sleep(1.2)
        self.game.minimize()
        self.step("the game is minimized", 0.8)
        self.game.minimize(False)
        self.step("the game is back", 1.2)

    def tutorial(self):
        """Hints like subtitles over a moving 3D world, then a menu on top of it."""
        for i in range(3):
            self.game.press("up", pause=0.02)
        self.keys("back to the main menu", "escape", stay=1.0)
        self.keys("help again", "down", "right", "enter", stay=1.0)
        self.keys("the tutorial starts", "right", "enter", stay=6.5)
        self.game.hold("up")
        self.step("driving", self.random.uniform(3.0, 4.0))
        self.keys("the pause menu", "escape", stay=2.2)
        self.game.hold("up", False)

    def play(self, parts):
        for part in parts:
            getattr(self, part)()
        self.steps.append((time.perf_counter(), "end"))


PARTS = ("pages", "many_changes", "windows", "moved", "tutorial")


def play(language, moji, seed, folder, parts=PARTS, whole_screen=False, screen_number=2, load=False, translator="lightweight", engine=None):
    vary = random.Random(seed * 7 + 1)
    screen, folder = second_screen(screen_number), Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    borderless = seed % 3 == 0
    if borderless:
        place = [screen["left"], screen["top"], screen["width"], screen["height"]]
    else:
        width = vary.choice([1280, 1440, 1600])
        place = [screen["left"] + vary.randint(10, 80), screen["top"] + vary.randint(5, 30), width, width * 9 // 16]
    helpers, recorders, game, app, about = [], {}, None, None, {}
    try:
        desk = Helper("tests.real.windows")
        helpers.append(desk)
        desk.order(do="open", name="background", rect=[screen["left"], screen["top"], screen["width"], screen["height"]], plain=True)
        heavy = None
        if load:
            heavy = Helper("tests.goals.load")
            helpers.append(heavy)
        game = Game(language, *place, borderless=borderless, name=folder.name)
        began = time.monotonic()
        if moji != "none":
            command = [sys.executable, "-X", "utf8", "-m", "meikipop.main"] if moji.split(":")[0] == "source" else \
                [sys.executable, "-X", "utf8", str(ROOT / "tests/real/old_moji.py"), moji[4:]] if moji.startswith("old:") else [os.path.abspath(moji)]
            window = json.dumps(followed_window._describe(game.id)[1:], ensure_ascii=False)
            settings = {"Settings": {"ocr_provider": "Chrome Screen AI (local)", "guide_seen": "true", "online_offer_seen": "true", "app_theme": "Moji", "preset": "Game"},
                        "Translate": dict(translate_enabled="true", translate_area=str(screen_number) if whole_screen else "window",
                                          translate_window=window, translate_engine=engine or Offline.NAME,
                                          offline_download="yes", offline_quality=translator, translate_source_lang=SOURCE[language],
                                          translate_interval_seconds="0.5", control_bar_enabled="false")}
            copy = {"PYTHONPATH": moji[7:]} if moji.startswith("source:") else {}  # see series.py
            app = start_safely.Started(command, settings, link_models, {"QT_QPA_PLATFORM": "windows", "MOJI_RECORDABLE": "1", "MOJI_TIMINGS": "1", **copy})
            app.__enter__()
            app.wait_until_up()
        time.sleep(max(0.0, 7 - (time.monotonic() - began)))
        places = {"game": game.id}
        if app:
            deadline = time.monotonic() + 40
            while time.monotonic() < deadline and not (overlay := overlay_of(start_safely.children_of(app.app.pid))):
                time.sleep(0.3)
            if not overlay:
                print(app.read()[-3000:], "windows:", *start_safely.windows_of(start_safely.children_of(app.app.pid)), sep="\n")
                for log in Path(app.folder).rglob("*.log"):
                    print(log.name, log.read_text(encoding="utf-8", errors="replace")[-1500:])
                raise RuntimeError("Moji shows no translations")
            places["overlay"] = overlay
            time.sleep(4)  # the translator has warmed up
        inside = part_of(game, screen)
        area = [screen["left"], screen["top"], screen["width"], screen["height"]]
        recorders["game"] = Helper("tests.real.recorder", "window", game.id, folder / "game.pkl", ",".join(map(str, inside)))
        recorders["screen"] = Helper("tests.real.recorder", "monitor", monitor_at(screen["left"] + 9, screen["top"] + 9), folder / "screen.pkl")
        if app:
            recorders["overlay"] = Helper("tests.real.recorder", "window", places["overlay"], folder / "overlay.pkl", "0,0,0,0")
        if bar := taskbar_at(monitor_at(screen["left"] + 9, screen["top"] + 9)):
            places["taskbar"] = bar
        watcher = Watcher(places)
        watcher.start()
        time.sleep(0.5)
        round = Round(game, desk, screen, seed, folder.resolve())
        round.play(parts)
        watcher.running = False
        for recorder in recorders.values():
            recorder.process.stdin.close()
        for recorder in recorders.values():
            recorder.process.wait(120)
        about = dict(language=language, seed=seed, moji=moji, whole_screen=whole_screen, borderless=borderless, screen=area, inside=inside,
                     steps=round.steps, places=watcher.seen, windows=[json.loads(line) for line in desk.lines if '"t"' in line],
                     load=[float(line) for line in heavy.lines if re.fullmatch(r"[\d.]+\s*", line)] if heavy else [],
                     safe=app.is_safe() if app else True, translator=translator, engine=engine or "")
        if app:
            (folder / "moji.log").write_text(app.read(), encoding="utf-8")
        (folder / "about.json").write_text(json.dumps(about, ensure_ascii=False), encoding="utf-8")
    finally:  # each one, even if another can't be closed
        for close in [*(h.process.kill for h in [*recorders.values(), *helpers]), *([game.close] if game else []), *([app.__exit__] if app else [])]:
            try:
                close()
            except Exception as e:
                print("could not be closed:", repr(e), file=sys.stderr)
    return about


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--language", default="zh_CN", choices=["zh_CN", "ja", "ko", "en"])
    parser.add_argument("--moji", default="source")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--parts", nargs="*", default=PARTS, choices=PARTS)
    parser.add_argument("--whole-screen", action="store_true")
    parser.add_argument("--load", action="store_true")
    parser.add_argument("--engine")
    parser.add_argument("--screen", type=int, default=2)
    parser.add_argument("--name")
    args = parser.parse_args()
    name = args.name or f"{args.language}-{args.seed}"
    play(args.language, args.moji, args.seed, OUTPUT / name, args.parts, args.whole_screen, args.screen, args.load, engine=args.engine)
    print(OUTPUT / name)


if __name__ == "__main__":
    main()
