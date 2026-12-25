# meikipop/translate/worker.py
"""Background loop for translate mode. Three things run side by side, so that none waits for another:

  - Watching (this thread, about 15 times a second): takes a screenshot and compares what is behind each
    translation. Text that is covered or moved loses its translation at once. Text that comes back or
    only moved gets it back, without reading or translating again. Only this thread changes `blocks` and `hidden`.
  - Reading: when the picture changed, the OCR reads it and _merge() works out which text is new.
  - Translating: only new text is translated, and each translation is shown as soon as it is ready.
"""
import difflib
import itertools
import logging
import queue
import re
import threading
import time
import unicodedata
import weakref
from collections import OrderedDict, deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace

import cv2
import numpy as np
from PIL import Image
from PyQt6.QtCore import QObject, pyqtSignal

from meikipop.config.config import config, IS_WAYLAND
from meikipop.translate.engines import ENGINES, get_engine, TranslationError, RateLimited, ModelNotReady, \
    GoogleFree, MicrosoftFree, Offline, LocalAI
from meikipop.dictionary.lookup import normalize_long_vowels
from meikipop.gui.ui_theme import display_name
from meikipop.ocr.interface import BoundingBox, Paragraph
from meikipop.ocr.ocr import DEFAULT_PROVIDER
from meikipop.translate import look as looks, watch
from meikipop.translate.offline import describe_context, detect_language
from meikipop.utils.logger import CONSOLE_ONLY
from meikipop.utils.open_windows import open_windows

if IS_WAYLAND:
    from meikipop.screenshot import wayland_mss_shim
    mss = wayland_mss_shim.MSSModuleShim()
else:
    import mss

logger = logging.getLogger(__name__)

MAX_JITTER = 0.15  # up to 15% of characters (at least 1) may differ and still count as the same text
CACHE_SIZE = 500
RECENT_LINES = 4           # earlier lines that the offline translator gets as context
NEARBY_TEXTS = 6
MIN_REQUEST_GAP = 1.5      # seconds between two requests to an online translator, at most
WATCH_EVERY = 0.03         # seconds between two looks at the screen while translations are shown (plus the work)
IDLE_EVERY = 0.2           # the same while there are none
SETTLE = 0.35              # text must stay the same for this long before it is translated (typewriter text)
CALM_SHARE = 0.015         # less of the picture than this changes between two looks: nothing is moving
FOLLOW_AFTER = 0.3         # look for moved text after this long, even if something else keeps moving (a video)
REMEMBER = 12              # seconds to remember hidden text, which may only be covered by a menu
SEARCH_TIME = 0.04         # seconds to spend on finding moved text before looking at the screen again
READ_AGAIN = 0.1           # when a shown text may have changed, read the screen again this soon
CUT_OFF_FOR = 3.0          # seconds that the visible rest of a half covered text isn't translated by itself
COVER_TIME = 1.0           # letters that change this soon after another window or tab came up are covered by it
GLANCE_EVERY = 0.01        # seconds between two checks of the open windows while waiting for the next look
ALERT_FOR = 0.3            # seconds to look as often as possible after a window moved: it takes a moment to be drawn
NEW_PAGE_CHANGE = 0.05     # share of the picture beside the texts that changes at once when a page is replaced
# A region drawn around subtitles is small, so it is quick to read, and its lines are gone again after a second or two
SUBTITLE_HEIGHT = 1 / 3    # a region up to this share of the screen's height counts as one for subtitles
SUBTITLE_EVERY = 0.12      # seconds between two readings while the picture behind the subtitles moves
CONFIRM_AFTER = 0.2        # read a new line once more after this long, because it may have been read while fading in
CONFIRM_FOR = 1.5          # after this long, what was read first stays
SUDDEN = 60                # a dot that changes this much (0-255) between two looks: not just a slowly moving picture
SUDDEN_DOTS = 40           # this many such dots, and three times as many as usual: new text or another picture
GROWING = 0.4              # a caption that got no new words for this long is complete
PARTS_EVERY = 0.7          # until then, its translation is updated this often
AT_ONCE = 3                # translations at the same time, so a new line never waits for the one before it
STILL_FOR = 0.06           # seconds without any change before a text that was covered is shown again
FADES_FOR = 0.4            # seconds that a closing window may take to fade out
HOLD = 20                  # seconds to wait for the next translation before the old one is hidden anyway
OFFLINE_AT_ONCE = 4        # texts given to the offline translator together, as many as it works on at the same time
BACKOFF_START = 30         # first pause after a "too many requests" answer, doubling up to BACKOFF_MAX
BACKOFF_MAX = 300
JOINED = r'\u3040-\u30ff\u3400-\u9fff\uff00-\uffef'  # Japanese and Chinese, written without spaces


@dataclass
class Spot:
    """Where the overlay draws a translation, in screenshot pixels. It never changes while the text stays where it
    is. Copies of a block share it, because the overlay fills it in later, from the other thread."""
    text: str = ""
    px: int = 0
    rect: tuple = ()            # left, top, width, height
    fits: bool = True
    drawn: tuple = ()           # everything it covers, as (left, top, right, bottom)

    def moved(self, dx, dy):
        x, y, *size = self.rect or (0, 0, 0, 0)
        return replace(self, rect=self.rect and (x + dx, y + dy, *size),
                       drawn=self.drawn and watch.shifted(self.drawn, dx, dy))


@dataclass
class TranslatedBlock:
    original: str
    translated: str
    # position inside the area, as fractions 0..1 (left, top, width, height)
    x: float
    y: float
    w: float
    h: float
    look: object = None  # a look.Look, only for the "Blend In" style
    # What the worker needs to follow the text on the screen. Positions are in screenshot pixels.
    lines: list = field(default_factory=list, repr=False)
    size: float = 0.0           # height of a character
    vertical: bool = False
    watched: object = field(default=None, repr=False)   # a watch.Watched
    read_at: float = 0.0        # when the screenshot it was read from was taken
    settled: bool = False       # not being typed or changed any more, so it may be translated
    nearby: object = field(default=None, repr=False)    # (rect, pixels) where more of it would appear
    uid: int = field(default_factory=itertools.count(1).__next__)  # stays the same in copies of the block
    replaces: tuple = ()        # uids of blocks that are shown until this one is translated
    busy_since: list = field(default_factory=list, repr=False)  # times when the background moved
    doubt_since: float = 0.0    # its letters changed then. It stays until the screen has been read again
    misses: int = 0             # how often that found no text here
    other: str = ""             # a slightly different text that was read here since then
    outgoing: float = 0.0       # other text is here since then: this only stays until that is translated
    hidden_since: float = 0.0
    last_hidden: float = 0.0
    returning: tuple = ()       # hidden, but readable again: since when, and what it looked like at which time
    searches: int = 0           # how often it was looked for elsewhere since it was hidden
    hides: int = 0              # how often it was hidden lately: a restless text has to calm down first
    failed: bool = False        # the translator had no answer
    looked_at: float = 0.0
    outdated: bool = False      # its background changed, so the look must be read again
    paragraph: object = field(default=None, repr=False)  # what the OCR gave
    around: object = field(default=None, repr=False)    # pixels of the empty space that the translation uses
    clip: tuple = ()            # areas where something lies on top of the space that the translation also uses
    spot: Spot = field(default_factory=Spot)
    font_px: int = 0            # the size that this text had earlier
    on_top: tuple = ()          # the windows that the text is in, see _windows_over
    on_top_changed: float = 0.0  # when another window or tab came up there
    window_came: float = 0.0    # the same, but only for windows
    confirmed: bool = False     # subtitles only: read the same way twice, so it is certain
    first_seen: float = 0.0     # subtitles only: when the first words of it were read
    grown_from: float = 0.0     # subtitles only: when the shorter text that it continues was shown
    shown_at: float = 0.0
    early: str = ""             # the translation, while it isn't certain yet that the text was read correctly
    waits: bool = False         # translated, but another part of the text that it replaces isn't yet

    @property
    def shown(self):
        return bool(self.translated) and not self.waits and not self.hidden_since


class Style:
    """How a text was shown, without its pictures. The overlay fills in the font size a moment later."""

    def __init__(self, size, color, block):
        self.size, self.color, self.font_px = size, color, block.font_px
        self._block = weakref.ref(block)

    def update(self):
        block = self._block()
        if block:
            self.font_px = block.font_px or self.font_px


class Frame:
    """One screenshot."""

    def __init__(self, shot, taken_at, windows=()):
        self.shot, self.taken_at, self.windows = shot, taken_at, windows
        self.pixels = np.frombuffer(shot.raw, np.uint8).reshape(shot.height, shot.width, 4)
        self.dots = np.ascontiguousarray(self.pixels[2::5, 2::5, :3])  # enough to notice any new text, and quick
        self._made = {}

    def _once(self, name, make):
        if name not in self._made:
            self._made[name] = make()
        return self._made[name]

    @property
    def rgb(self):
        return self._once("rgb", lambda: cv2.cvtColor(self.pixels, cv2.COLOR_BGRA2RGB))

    @property
    def gray(self):
        return self._once("gray", lambda: cv2.cvtColor(self.pixels, cv2.COLOR_BGRA2GRAY))

    @property
    def half(self):
        return self._once("half", lambda: cv2.resize(self.gray, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA))

    def changes(self, other):
        """Which of the dots look different in the other screenshot."""
        if other is None or other.dots.shape != self.dots.shape:
            return np.ones(self.dots.shape[:2], bool)
        return watch.difference(self.dots, other.dots) > watch.NOTICEABLE

    def sudden_changes(self, other) -> int:
        if other is None or other.dots.shape != self.dots.shape:
            return 0
        return int(np.count_nonzero(watch.difference(self.dots, other.dots) > SUDDEN))


class TranslateSignals(QObject):
    # area rect (physical pixels: left, top, width, height) and list of TranslatedBlock.
    # An empty list means "hide".
    result = pyqtSignal(dict, list)
    error = pyqtSignal(str)
    notice = pyqtSignal(str)  # something the user should know, shown for a moment


def parse_region(value: str):
    try:
        x, y, w, h = (int(v) for v in value.split(","))
        if w > 5 and h > 5:
            return {"left": x, "top": y, "width": w, "height": h}
    except (ValueError, AttributeError):
        pass
    return None


def get_translate_area():
    """The rect to translate: the dragged region, or a whole screen."""
    if config.translate_area == "region":
        return parse_region(config.translate_region)
    try:
        with mss.mss() as sct:
            mon = sct.monitors[int(config.translate_area)]
            return {k: mon[k] for k in ("left", "top", "width", "height")}
    except (ValueError, IndexError):
        return None


def screen_height(area) -> int:
    """The height of the screen that the area is on. 0 if unknown."""
    x, y = area["left"] + area["width"] / 2, area["top"] + area["height"] / 2
    with mss.mss() as sct:
        return next((m["height"] for m in sct.monitors[1:] if m["left"] <= x < m["left"] + m["width"] and
                     m["top"] <= y < m["top"] + m["height"]), 0)


def _compact(text: str) -> str:
    return re.sub(r"\s+", "", text)


def _clean(text: str) -> str:
    """Fix OCR'd long-vowel dashes and join line breaks (Korean lines get a space, Japanese and Chinese don't)."""
    text = normalize_long_vowels(text)
    text = re.sub(rf'(?<=[{JOINED}])\s*\n\s*(?=[{JOINED}])', '', text.strip())
    return re.sub(r'\s*\n\s*', ' ', text)


def _numbers(text: str):
    return re.findall(r"\d+", unicodedata.normalize("NFKC", text))


def _has_source_text(text: str) -> bool:
    """False for things like '10:02', '36' or 'NVIDIA DLSS', which need no translation."""
    return bool(re.search(r"[\u3041-\u30fa\u3400-\u9fff\uac00-\ud7af]", text))


def _swap_numbers(old_text: str, new_text: str, translated: str):
    """Same sentence, different numbers (countdowns, scores): update the numbers in the existing
    translation. Returns None when that can't be done safely, so the text gets translated again."""
    old, new = _numbers(old_text), _numbers(new_text)
    if len(old) != len(new) or sorted(old) != sorted(_numbers(translated)):
        return None
    mapping = {}
    for o, n in zip(old, new):
        if mapping.setdefault(o, n) != n:
            return None
    return re.sub(r"\d+", lambda m: mapping[m.group()], unicodedata.normalize("NFKC", translated))


def _same_text(a: str, b: str, ignore_numbers: bool = False) -> bool:
    """True if two OCR reads are the same text with a little jitter. A changed number is a real
    change (unless ignore_numbers), never jitter."""
    a, b = _compact(a), _compact(b)
    if ignore_numbers:
        a, b = re.sub(r"\d+", "0", a), re.sub(r"\d+", "0", b)
    elif _numbers(a) != _numbers(b):
        return False
    if a == b:
        return True
    ops = difflib.SequenceMatcher(None, a, b).get_opcodes()
    changed = sum(max(i2 - i1, j2 - j1) for tag, i1, i2, j1, j2 in ops if tag != "equal")
    return changed <= max(1, int(MAX_JITTER * max(len(a), len(b)))) and min(len(a), len(b)) >= 3


def _only_letters(text: str) -> str:
    """Without spaces and punctuation, which the OCR often adds, drops or mixes up."""
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text))


def _same_letters(a: str, b: str) -> bool:
    """The OCR sometimes reads the rows of a text in another order. Then it is still the same text."""
    x, y = _only_letters(a), _only_letters(b)
    return x == y or len(x) > 3 and sorted(x) == sorted(y) and sorted(_numbers(a)) == sorted(_numbers(b))


def blends_in() -> bool:
    """Whether translations are drawn over the text and made to look like the original."""
    return config.translate_style == "blend" and \
        not (config.translate_area == "region" and config.translate_display == "box")


def _covered_by(lines, others) -> float:
    """How much of the lines (0 to 1) lies in the other lines."""
    total = shared = 0
    for a in lines:
        total += max(0, a[2] - a[0]) * max(0, a[3] - a[1])
        shared += sum(max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
                      for b in others)
    return min(1.0, shared / total) if total else 0.0


class TranslateWorker(threading.Thread):
    def __init__(self, shared_state, ocr_processor):
        super().__init__(daemon=True, name="TranslateWorker")
        self.shared_state = shared_state
        self.ocr_processor = ocr_processor
        self.signals = TranslateSignals()
        self.cache = OrderedDict()
        self.recent = deque(maxlen=RECENT_LINES)  # (original, translation) of the latest lines
        self.nearby = {}  # text -> other texts on the screen, the closest first
        self.told_about = set()  # OCR engines the user was told can't read Korean
        self.pools = None  # the threads for reading and translating. Without them, _tick does everything itself
        self.answers = queue.Queue()  # what those threads found out, for the watching thread
        self.generation = 0
        self.titles = {}         # window -> (its title, when that changed lately)
        self.alert_until = 0.0   # a window moved or came up just now
        self.wants_reset = False
        self.on_ready = None  # is told about each translation as soon as it is ready
        self._sct = None
        self._clear()

    def reset(self):
        """Forget what's on screen, so the next scan translates again."""
        if self.is_alive() and threading.current_thread() is not self:
            self.wants_reset = True  # the watching thread does it, so nothing changes under its feet
        else:
            self._clear()

    def _clear(self):
        self.wants_reset = False
        self.generation += 1     # answers that are still on their way no longer count
        self.area = None
        self.frame = None        # the latest screenshot
        self.shown_frame = None  # the one that the translations on the screen belong to
        self.read_frame = None   # the one that was read last
        self.changed_since = 0.0
        self.last_read_end = 0.0
        self.restless = None     # how often each part of the screen changes, from 0 to 1
        self.fruitless = 0       # readings in a row that found nothing new
        self.usual_changes = 0.0  # how many dots change suddenly between two looks, on average
        self.appeared_at = 0.0   # when many more did: something new came up
        self.reading = False
        self.translating = []    # the texts of each request that is on its way
        self.small = None        # whether the area is small enough for subtitles
        self.blocks = []         # text that is on the screen now, translated or not
        self.hidden = []         # text that was, and may come back or have moved
        self.last_seen = []      # (text, lines) of the previous reading
        self.was_calm = True
        self.shifts = []         # (how far, when) texts moved
        self.moves = 0
        self.text_at = 0.0       # when text was last found
        self.dirty = False       # what is shown must be updated
        self.banner = ""         # a problem to tell the user about
        self.styles = OrderedDict()  # text -> the Style it was last shown with
        self.recent.clear()
        self.nearby = {}
        self.empty_since = None
        self.warning = ""  # shown instead of translations, because the OCR engine can't read the language
        self.last_request_time = 0.0
        self.blocked_until = 0.0
        self.backoff = 0

    def run(self):
        logger.debug("Translate thread started.")
        self.pools = ThreadPoolExecutor(1, "TranslateRead"), ThreadPoolExecutor(AT_ONCE, "TranslateText")
        while self.shared_state.running:
            started = time.perf_counter()
            try:
                area = get_translate_area() if (config.translate_enabled and config.is_enabled) else None
                if not area:
                    self._close_capture()
                    time.sleep(0.3)
                    continue
                self._tick(area)
            except Exception:
                if not self.shared_state.running:
                    break  # Moji is closing, and the overlay is gone already
                logger.exception("Error in translate loop. Continuing...")
                self._close_capture()
                time.sleep(1)
            pause = WATCH_EVERY if self.blocks or self.hidden or self.reading else IDLE_EVERY
            self._pause(max(pause, (time.perf_counter() - started) * 0.5))  # leave time for a slow PC's other work
        self._close_capture()
        for pool in self.pools:
            pool.shutdown(wait=False, cancel_futures=True)

    def _pause(self, seconds):
        """Wait for the next look, but not when another window comes up in front of a text."""
        end = time.perf_counter() + seconds
        while (now := time.perf_counter()) < end:
            time.sleep(min(GLANCE_EVERY, end - now))
            if self.blocks and self.frame and self.area:
                windows = open_windows()
                if any(self._windows_over(b, windows) != b.on_top for b in self.blocks):
                    self.alert_until = time.perf_counter() + ALERT_FOR
                if time.perf_counter() < self.alert_until:
                    return

    # ---- one round ----

    def _tick(self, area):
        if self.wants_reset or (self.area is not None and area != self.area):
            shown = bool(self.blocks)
            self._clear()
            self.dirty = shown
        self.area = area
        if self.small is None:
            self.small = config.translate_area == "region" and area["height"] <= SUBTITLE_HEIGHT * screen_height(area)
        if self._cannot_read_korean(area):
            return
        frame = self._grab(area)
        before, self.frame = self.frame, frame
        self._note_windows(frame)
        if before is None or frame.shot.raw != before.shot.raw:
            changed = frame.changes(before) if before else np.zeros(frame.dots.shape[:2], bool)
            calm = np.count_nonzero(changed) < CALM_SHARE * changed.size
            if self.restless is None or self.restless.shape != changed.shape:
                self.restless = np.zeros(changed.shape, np.float32)
            cv2.accumulateWeighted(changed.astype(np.float32), self.restless, 0.06)
            sudden = frame.sudden_changes(before)
            if sudden > max(SUDDEN_DOTS, 3 * self.usual_changes):
                self.appeared_at = frame.taken_at
            self.usual_changes += 0.06 * (sudden - self.usual_changes)
            self._follow(frame, calm, before)
        else:
            calm = True
            # What had to wait until things stand still is due now
            if self.hidden or not self.was_calm or any(b.doubt_since or b.outgoing or b.busy_since or b.outdated or
                                                       b.spot.drawn and b.around is None
                                  for b in self.blocks):
                self._follow(frame, calm, before)
        self.was_calm = calm
        self._show()
        self._read_if_needed(frame, calm)
        self._take_answers()
        self._translate_if_needed()
        self._take_answers()
        self._show()

    def _grab(self, area):
        now = time.perf_counter()
        if self.pools is None:
            with mss.mss() as sct:
                return Frame(sct.grab(area), now, open_windows())
        if self._sct is None:
            self._sct = mss.mss()  # starting it each time would cost more than the screenshot
        return Frame(self._sct.grab(area), now, open_windows())

    def _close_capture(self):
        if self._sct is not None:
            try:
                self._sct.close()
            except Exception:
                logger.debug("Could not close the screen capture", exc_info=True)
            self._sct = None

    def _start(self, pool, work, *args):
        """Run something that takes long beside this thread."""
        generation = self.generation

        def job():
            try:
                answer = work(*args)
            except Exception:
                logger.exception("Error in translate mode. Continuing...")
                answer = None
            self.answers.put((generation, work.__name__, answer))
        if self.pools is None:
            job()
        else:
            self.pools[pool].submit(job)

    def _take_answers(self):
        while True:
            try:
                generation, kind, answer = self.answers.get_nowait()
            except queue.Empty:
                return
            if generation != self.generation:
                continue
            if kind == "_read":
                self.reading = False
                self.last_read_end = time.perf_counter()
                if answer is None:
                    self.read_frame = None  # the OCR engine isn't ready: try again
                else:
                    self._merge(*answer)
            elif kind == "_translate_all":
                self.translating = [t for t in self.translating if answer is not None and t != answer]
            else:
                self._translated(*answer)

    @property
    def subtitles(self) -> bool:
        """Whether to be as quick as possible. Online OCR engines never get that many screenshots."""
        return bool(self.small) and bool(getattr(self.ocr_processor.ocr_backend, "runs_locally", False))

    # ---- watching ----

    def _follow(self, frame, calm, before):
        """Decide from the letters whether each text is still there. Hide the translation if it is covered, moved or
        gone. If other text may have taken its place, keep it until that has been read and translated."""
        now = frame.taken_at
        states = {b.uid: watch.SAME if b.outgoing else b.watched.compare(frame.pixels) for b in self.blocks}
        changed = [b for b in self.blocks if states[b.uid] == watch.GONE]
        covered = {b.uid for b in self.blocks if self._is_covered(b, states[b.uid], now)}
        if covered:  # Windows says so, which is the quickest answer: hide these before anything else is worked out
            for b in self.blocks:
                if b.uid in covered:
                    self._hide(b, now)
            self.blocks = [b for b in self.blocks if b.uid not in covered]
            changed = [b for b in changed if b.uid not in covered]
            self._show()
        outgoing = [b for b in self.blocks if b.outgoing]
        moving = bool(changed) and (self._is_new_page(changed, frame, before, now) or self._has_moved(changed, frame)) \
            or self._has_scrolled(changed + outgoing, frame, before, now)
        waited_for = {uid for b in self.blocks if not b.failed for uid in b.replaces}
        staying = []
        for b in self.blocks:
            state = states[b.uid]
            if b.outgoing:
                stays = not moving and now - b.outgoing < HOLD and \
                    (b.uid in waited_for or self._may_be_text(b, frame, now))
                state = watch.KEPT
            elif state in (watch.SAME, watch.KEPT):
                b.doubt_since, b.misses, b.other, stays = 0.0, 0, "", True
            else:
                stays = state == watch.PARTLY or not moving and self._may_be_text(b, frame, now)
                b.doubt_since = b.doubt_since or now
                state = watch.KEPT
            if not stays:
                self._hide(b, now)
                continue
            if state == watch.KEPT and not b.doubt_since:
                b.busy_since = [t for t in b.busy_since if now - t < 1.5] + [now]
            staying.append(self._update_look(b, frame, state, now, calm))
        self.blocks = staying
        self._show()  # hide what is gone first: everything after this takes longer
        if self.hidden:
            self._bring_back(frame, calm, now, before or frame)

    def _windows_over(self, b, windows):
        """The windows that the text is in or behind, and the title of the last one: a browser puts its tab there."""
        x, y = self.area["left"], self.area["top"]
        x0, y0, x1, y1 = watch.shifted(looks.union(b.lines), x, y)
        found = []
        for w in windows:
            left, top, right, bottom = w.rect
            if left < x1 and right > x0 and top < y1 and bottom > y0:
                found.append((w.id, w.rect))
                if left <= x0 and top <= y0 and right >= x1 and bottom >= y1:
                    return tuple(found), self._title(w)
        return tuple(found), ""

    def _title(self, w):
        """Without numbers, and "" for a program that keeps changing its title, for example to show its speed."""
        title, times = re.sub(r"\d+", "", w.title), self.titles.get(w.id, ("", ()))[1]
        return "" if len(times) > 6 else title

    def _note_windows(self, frame):
        now, titles = frame.taken_at, {}
        for w in frame.windows:
            title = re.sub(r"\d+", "", w.title)
            before, times = self.titles.get(w.id, (title, ()))
            times = tuple(t for t in times if now - t < 10)
            titles[w.id] = title, times if title == before else times + (now,)
        self.titles = titles
        for b in self.blocks:
            on_top = self._windows_over(b, frame.windows)
            if on_top != b.on_top:
                if b.on_top and (on_top[0] != b.on_top[0] or on_top[1] and b.on_top[1]):
                    b.on_top_changed = now
                    self.alert_until = time.perf_counter() + ALERT_FOR  # it may not be drawn yet
                    if on_top[0] != b.on_top[0]:
                        b.window_came = now
                b.on_top = on_top

    def _is_covered(self, b, state, now):
        """The letters are not what they were. Did another window or tab come up there? Then what is there now has
        nothing to do with the old translation, even if it is text too."""
        if state in (watch.KEPT, watch.PARTLY) and not b.outgoing:
            # A new window fades in, so the first sign of it is enough. Over a video there are always such signs
            return b.window_came > now - ALERT_FOR and not self._is_busy(b, now)
        if state != watch.GONE and not b.outgoing:
            return False
        since = b.outgoing or b.doubt_since or now
        return bool(b.on_top_changed) and b.on_top_changed > since - COVER_TIME

    def _has_scrolled(self, changed, frame, before, now):
        """Whether the page moved so far that the old text is no longer on it."""
        for b in changed[:3] if before is not None else ():
            shift = None if self._is_busy(b, now) else b.watched.scrolled(frame.pixels, before.pixels)
            if shift and not self._rolled_up(b, shift):
                return True
        return False

    def _is_new_page(self, changed, frame, before, now):
        """Most texts are gone at once and so is what was around them. New subtitles or dialogue are only a text or
        two, and the rest of a menu stays as it was."""
        known = [b for b in self.blocks if not b.outgoing]
        fresh = [b for b in changed if not b.doubt_since]
        if len(fresh) < 3 or len(fresh) < 0.6 * len(known) or any(self._is_busy(b, now) for b in fresh):
            return False
        beside = np.ones(frame.dots.shape[:2], bool)
        for b in known:
            x0, y0, x1, y1 = (v // 5 for v in b.watched.rect)
            beside[y0:y1 + 1, x0:x1 + 1] = False
        return bool(beside.any()) and float(frame.changes(before)[beside].mean()) > NEW_PAGE_CHANGE

    def _may_be_text(self, b, frame, now):
        """If this says no, the text is certainly gone. Otherwise the OCR has to find out what is there now."""
        return b.watched.text_here(frame.pixels) or self._is_busy(b, now) and \
            (b.watched.strokes_here(frame.pixels) or not b.watched.can_tell(frame.pixels))

    def _hide(self, b, now):
        b.hides = b.hides + 1 if now - b.last_hidden < 5 else 1
        if b.original in self.styles:
            self.styles[b.original].update()
        b.hidden_since = b.last_hidden = now
        b.searches, b.returning = 0, ()
        self.fruitless = 0  # something else may be there now
        b.doubt_since, b.misses, b.other, b.around, b.clip = 0.0, 0, "", None, ()
        if not b.outgoing:
            self.hidden.append(b)
        self.dirty |= bool(b.translated)

    def _rolled_up(self, b, shift):
        """Live captions move up by a line when the next one starts. That isn't scrolling: the text goes on."""
        return self.subtitles and abs(shift[0]) <= watch.STEP and -2.2 * b.size <= shift[1] < 0

    def _has_moved(self, changed, frame):
        """Whether one of these texts is now somewhere else. Then the page scrolled or a window moved, and what is in
        the old place has nothing to do with the old translation."""
        longest = sorted((b for b in changed if b.translated), key=lambda b: -b.watched.sample.size)[:3]
        for b in longest:
            shift = b.watched.find(frame.gray)
            if shift and max(map(abs, shift)) > watch.STEP and not self._rolled_up(b, shift) and \
                    b.watched.is_at(frame.pixels, *shift):
                return True
        return False

    @staticmethod
    def _is_busy(b, now):
        """Whether the background keeps moving, as in a video."""
        b.busy_since = [t for t in b.busy_since if now - t < 3]
        return len(b.busy_since) >= 3

    def _update_look(self, b, frame, state, now, calm):
        """Keep the cover right when the background changes. The translation itself stays exactly as it is."""
        busy = self._is_busy(b, now)
        b.outdated |= state == watch.KEPT
        if busy:
            b.around = None
            if b.clip:
                b, self.dirty = replace(b, clip=()), True
        elif b.spot.drawn and not b.outgoing and not b.doubt_since:
            area = watch.clip(b.spot.drawn, frame.pixels)
            pixels = watch.cut(frame.pixels, area)
            if b.around is None or b.around[0] != area:
                b.around = area, watch.cut((self.shown_frame or frame).pixels, area).copy()
            clip = watch.changed_areas(b.around[1], pixels, area)
            if _covered_by(b.lines, clip) > 0.5:  # its own background changed: a highlight, not something on top
                b.around, clip = (area, pixels.copy()), ()
            # The letters are all still there, so nothing lies on them: at most a window's shadow. Without this
            # the original text would show through the translation there
            edge = max(2, round(0.15 * b.size))
            clip = watch.outside(clip, [(r[0] - edge, r[1] - edge, r[2] + edge, r[3] + edge) for r in b.lines])
            if clip != b.clip:
                b, self.dirty = replace(b, clip=clip), True
        if (b.doubt_since or b.outgoing) and not busy:
            return b  # what is here now may be a window or other text, so its colors say nothing
        if not calm and not busy and state != watch.SAME:
            # Wait until things stand still here: the text itself may be gone at the next look. Elsewhere a video may
            # go on for hours, and a cover that was read through a window that fades out must not stay that long
            return b
        if b.look is None or not b.outdated or now - b.looked_at < (0.5 if busy or b.doubt_since else 0):
            return b
        b.outdated = False
        new = looks.read_look(frame.rgb, b.lines, b.size, b.vertical, b.look)
        b.looked_at = now
        if new is None:
            return b
        new = looks.with_background(b.look, new, b.watched.recolored)
        if new is b.look:
            return b
        self.dirty |= b.shown
        return replace(b, look=new)

    def _bring_back(self, frame, calm, now, before):
        """Text only counts as found once it stands still: it must be in the same place in two screenshots."""
        def is_at(b, shift):
            return b.watched.is_at(frame.pixels, *shift) and b.watched.is_at(before.pixels, *shift)
        waiting, found, searches = [], [], 0
        self.shifts = [(s, t) for s, t in self.shifts if now - t < 1]  # how far other texts moved just now
        started = time.perf_counter()
        if calm and not self.was_calm:
            for b in self.hidden:
                b.searches = 0  # it was scrolling or being dragged until now, so nothing could be found yet
        try_moved = calm or any(now - b.hidden_since > FOLLOW_AFTER for b in self.hidden)
        # Long texts first: they are the easiest to find, and what moved with them is then found at once
        for b in sorted(self.hidden, key=lambda b: (b.searches, -b.watched.sample.size)):
            if now - b.hidden_since > REMEMBER:
                continue
            if time.perf_counter() - started > SEARCH_TIME:
                waiting.append(b)  # its turn comes at the next look: hiding must never have to wait
                continue
            if now - b.window_came < ALERT_FOR:
                waiting.append(b)  # still readable through a window that is only fading in
                continue
            restless = min(0.25 * (b.hides - 1), 2.0) if b.hides > 1 else 0
            if now - b.hidden_since < restless:
                waiting.append(b)
                continue
            if self._is_fading_out(b, frame, now):
                waiting.append(b)  # its cover would get the colors of the window that is just going away
                continue
            shift = (0, 0) if is_at(b, (0, 0)) else None
            if shift is None and try_moved and now - b.hidden_since < 4:
                shift = next((s for s, _ in self.shifts if is_at(b, s)), None)
                if shift is None and b.searches < 4:
                    searches += 1
                    b.searches += 1
                    shift = b.watched.find(frame.gray) or (searches <= 3 and b.watched.find(frame.gray, frame.half))
                    if not shift or not is_at(b, shift):
                        shift = None
                    else:
                        self.shifts.append((shift, now))
            if shift is not None and _covered_by([watch.shifted(r, *shift) for r in b.lines],
                                                 [r for o in self.blocks + found for r in o.lines]) < 0.3:
                found.append(self._placed_at(b, frame, *shift))
            else:
                waiting.append(b)
        self.hidden = waiting
        if found:
            self.blocks = self.blocks + found
            self.dirty |= any(b.translated for b in found)

    @staticmethod
    def _is_fading_out(b, frame, now) -> bool:
        """Whether something that was in front of this hidden text is still going away: its letters can be read again,
        but the colors around them still change. Never waits long, because there may also be a video behind it."""
        if b.last_hidden - b.window_came > COVER_TIME:
            return False  # it wasn't a window that covered it
        if not b.watched.is_at(frame.pixels, 0, 0):
            b.returning = ()
            return False
        x0, y0, x1, y1 = b.watched.rect
        edge = round(b.size / 2)
        pixels = watch.cut(frame.pixels, watch.clip((x0 - edge, y0 - edge, x1 + edge, y1 + edge), frame.pixels))
        since, at, before = b.returning or (now, now, pixels.copy())
        if b.returning and np.percentile(watch.difference(before, pixels), 95) > 3:
            at, before = now, pixels.copy()
        b.returning = since, at, before
        return now - at < STILL_FOR and now - since < FADES_FOR

    def _placed_at(self, b, frame, dx, dy):
        height, width = frame.pixels.shape[:2]
        b.watched.move(frame.pixels, dx, dy)
        b = replace(b, on_top=(), on_top_changed=0.0, window_came=0.0, x=b.x + dx / width, y=b.y + dy / height, lines=[watch.shifted(r, dx, dy) for r in b.lines],
                    hidden_since=0.0, returning=(), around=None, clip=(), spot=b.spot.moved(dx, dy) if dx or dy else b.spot,
                    nearby=self._surroundings(frame, b.watched.rect, b.size))
        if dx or dy:
            b.hides = 0
            self.moves += 1
        if b.look:
            old = looks.moved(b.look, dx, dy)
            new = looks.read_look(frame.rgb, b.lines, b.size, b.vertical, old)
            b.look = looks.with_background(old, new, b.watched.recolored) if new else old
        return b

    # ---- reading ----

    def _read_if_needed(self, frame, calm):
        now = frame.taken_at
        if self.reading:
            return
        if self.subtitles:
            if not self._subtitle_due(frame, now):
                return
            self.read_frame, self.reading = frame, True
            self._start(0, self._read, frame, self.moves)
            return
        doubts = [now - b.doubt_since for b in self.blocks if b.doubt_since and not b.outgoing]
        if doubts and min(doubts) < 1.5:  # other text took the place of a translation: find out what it says
            if now - self.last_read_end < READ_AGAIN and self.pools:
                return
        else:
            changed = frame.changes(self.read_frame)
            if self.read_frame is not None and np.count_nonzero(changed) < 4 and \
                    not self._unsettled(now) and not doubts:
                self.changed_since = 0.0
                return
            self.changed_since = self.changed_since or now
            interval = max(config.translate_interval_seconds, 0.2) if self.pools else 0
            local, at_once = getattr(self.ocr_processor.ocr_backend, "runs_locally", False), False  # online: never more often
            if self._unsettled(now):
                interval = min(interval, SETTLE)
                # Reading itself took a part of the time already
                at_once = local and self.read_frame is not None and now - self.read_frame.taken_at >= SETTLE and \
                    any(not b.settled and now - b.first_seen < 3 for b in self.blocks)
            elif local and self.read_frame is not None and self.appeared_at > self.read_frame.taken_at:
                # Something came up on a moving picture: don't wait for the usual time. Less eager in a film with many cuts
                at_once = now - self.last_read_end >= (READ_AGAIN if self.fruitless < 5 else 3 * READ_AGAIN)
            elif self.fruitless >= 5:
                # Things move, but there is no new text: don't keep the PC busy for nothing. Wait even longer if only
                # a part that always moves changed, unless it fills the screen: a video may get a subtitle any moment.
                always = self.restless is not None and np.count_nonzero(changed & (self.restless < 0.15)) < 4
                if always and (self.restless > 0.15).mean() < 0.3:
                    interval *= 4
                elif now - self.text_at > 15:
                    interval *= 2
            if not at_once and (now - self.last_read_end < interval or
                                not (calm or now - self.changed_since > SETTLE)):
                return
        self.changed_since = 0.0
        self.read_frame = frame
        self.reading = True
        self._start(0, self._read, frame, self.moves)

    def _subtitle_due(self, frame, now) -> bool:
        """Read at once when the letters changed or words were added, and often while a video moves behind them."""
        blocks = [b for b in self.blocks if not b.outgoing]
        for b in blocks:
            b.confirmed |= now - b.first_seen > CONFIRM_FOR
        if self.read_frame is None or any(b.doubt_since for b in blocks):
            return True
        if any(not b.confirmed and now - b.read_at >= CONFIRM_AFTER for b in blocks) and \
                now - self.read_frame.taken_at >= SUBTITLE_EVERY:
            return True
        if np.count_nonzero(frame.changes(self.read_frame)) < 2:
            return False
        pause = SUBTITLE_EVERY * (2 if now - self.text_at > 15 else 1)
        return now - self.read_frame.taken_at >= pause or \
            any(not self._is_busy(b, now) and self._changed_nearby(b) for b in blocks)

    def _unsettled(self, now):
        """Text on a moving background can only be confirmed by reading it a second time."""
        return any(not b.translated and not b.failed and not b.settled and now - b.read_at > SETTLE
                   for b in self.blocks)

    def _read(self, frame, moves):
        img = Image.frombytes("RGB", frame.shot.size, frame.shot.bgra, "raw", "BGRX")
        with self.ocr_processor.ocr_lock:
            backend = self.ocr_processor.ocr_backend
            paragraphs = backend.scan(img) if backend else None
        if paragraphs is None:
            return None
        found = [f for f in (self._block(p, frame) for p in paragraphs) if f]
        found.sort(key=lambda f: (round(f.y, 2), f.x))
        return found, frame, moves

    def _block(self, p, frame):
        text = _clean(p.full_text)
        if not _has_source_text(text):
            return None
        height, width = frame.pixels.shape[:2]
        lines, size, vertical = looks.text_lines(p, width, height)
        look = looks.read_look(frame.rgb, lines, size, vertical)
        if look is None:
            return None
        watched = watch.Watched(frame.pixels, lines, size, vertical, look.letters, look.letters_at, look.color)
        if not watched.ok:
            return None
        look.letters = None  # no longer needed
        b = p.box
        block = TranslatedBlock(
            text, "", b.center_x - b.width / 2, b.center_y - b.height / 2, b.width, b.height,
            look if blends_in() else None, lines, size, vertical, watched, frame.taken_at, looked_at=frame.taken_at,
            nearby=self._surroundings(frame, watched.rect, size), paragraph=p, first_seen=frame.taken_at)
        block.on_top = self._windows_over(block, frame.windows)
        return block

    def _without(self, f, known, frame):
        """The OCR sometimes joins texts that it kept apart before. Returns the part that isn't known yet, or None."""
        height, width = frame.pixels.shape[:2]

        def is_known(word):
            x, y = word.box.center_x * width, word.box.center_y * height
            return any(r[0] - 2 <= x <= r[2] + 2 and r[1] - 2 <= y <= r[3] + 2 for b in known for r in b.lines)
        words = [w for w in f.paragraph.words or [] if not is_known(w)]
        if not words:
            return None
        edges = [(w.box.center_x - w.box.width / 2, w.box.center_y - w.box.height / 2,
                  w.box.center_x + w.box.width / 2, w.box.center_y + w.box.height / 2) for w in words]
        x0, y0, x1, y1 = looks.union(edges)
        return self._block(Paragraph("".join(w.text + (w.separator or "") for w in words).strip(), words,
                                     BoundingBox((x0 + x1) / 2, (y0 + y1) / 2, x1 - x0, y1 - y0),
                                     f.paragraph.is_vertical), frame)

    @staticmethod
    def _surroundings(frame, rect, size):
        """Where more of the same text would appear while it is still being typed."""
        x, y = round(1.5 * size), round(size)
        rect = watch.clip((rect[0] - x, rect[1] - y, rect[2] + x, rect[3] + y), frame.pixels)
        return rect, watch.cut(frame.pixels, rect).copy()

    def _merge(self, found, frame, moves):
        """Compare what was read with what is already known. Known text that the OCR missed or misread just stays:
        whether text is still there is decided by _follow, from the pixels."""
        now = frame.taken_at
        if moves != self.moves:
            self.read_frame = None  # something moved in the meantime, so these positions may be wrong
            return
        new, previous, self.last_seen = [], self.last_seen, [(f.original, f.lines) for f in found]
        self.text_at = now if found else self.text_at
        in_doubt = [b for b in self.blocks if b.doubt_since and not b.outgoing and b.doubt_since <= now]
        seen, styled_like = set(), {}
        # The first words of a caption, which are only shown until the longer text is translated
        shorter = {uid for b in self.blocks for uid in b.replaces} if self.subtitles else ()

        def is_sure(b):  # what only changed after this screenshot was taken still counts here
            return not b.outgoing and (not b.doubt_since or b.doubt_since > now)

        def same_place(a, b):
            return max(_covered_by(a.lines, b.lines), _covered_by(b.lines, a.lines)) > 0.5
        for f in found:
            for b in self.blocks:
                if is_sure(b) and same_place(b, f) and self._has_new_number(b, f, frame, previous):
                    b.doubt_since = now
                    in_doubt.append(b)
            stale = [b for b in self.blocks if (b in in_doubt or b.outgoing) and same_place(b, f)]
            sure = [b for b in self.blocks if is_sure(b) and _covered_by(b.lines, f.lines) > 0.5]
            fixed = [b for b in sure if b.translated and not self._continues(b, f)]
            grows = self.subtitles and any(self._goes_on(b, f) for b in sure + stale)
            if fixed and not grows and len(sure) + len(stale) > 1:  # only what changed may get another translation
                sure = fixed
                seen.update(b.uid for b in stale)
                f = self._without(f, sure, frame)
                if f is None:
                    for b in sure:
                        b.settled = True
                    continue
                stale, sure = [b for b in stale if same_place(b, f)], []
            seen.update(b.uid for b in stale)
            unsure = [b for b in stale if not b.outgoing]
            same = next((b for b in unsure if len(unsure) == 1 and self._reads_the_same(b, f)), None)
            if same:
                same.settled |= _only_letters(f.original) == _only_letters(same.original)  # the same way twice
                continue
            f.replaces = tuple(b.uid for b in sure + stale)
            known = [r for b in self.blocks if is_sure(b) and b.uid not in shorter for r in b.lines]
            again = any(len(_compact(f.original)) == len(_compact(t)) and _same_text(f.original, t, True) and
                        _covered_by(f.lines, lines) > 0.5 for t, lines in previous)  # the same way twice
            covered = _covered_by(f.lines, known)
            if covered >= 0.7 and not self._has_grown(f, covered, sure, again, now) and \
                    not self._was_misread(f, [b for b in sure if b.uid not in shorter], previous):
                for b in sure:  # a slip in between doesn't matter when it reads as it did at first
                    b.settled |= again or _only_letters(f.original) == _only_letters(b.original)
                continue
            if self.subtitles:
                self._continue_line(f, sure + stale)
            back = next((h for h in self.hidden if h.translated and same_place(h, f) and
                         (_only_letters(h.original) == _only_letters(f.original) or  # or only misread
                          _same_text(h.original, f.original) and h.watched.is_at(self.frame.pixels, 0, 0))), None)
            fading_in = back and self.frame.taken_at - back.window_came < ALERT_FOR  # still readable through a window
            if back and not fading_in and self._is_fading_out(back, self.frame, self.frame.taken_at):
                continue  # _bring_back does it in a moment
            if back and not fading_in and back.watched.is_at(self.frame.pixels, 0, 0):  # show it exactly as before
                self.hidden = [h for h in self.hidden if h is not back]
                self.blocks = [b for b in self.blocks if b.uid not in f.replaces] + \
                    [self._placed_at(back, self.frame, 0, 0)]
                self.dirty = True
                continue
            if back and now - back.hidden_since < CUT_OFF_FOR and self._may_be_cut_off(back):
                continue  # a part of it is still covered
            if any(now - h.hidden_since < CUT_OFF_FOR and self._may_be_cut_off(h) and self._is_part_of(f, h) for h in self.hidden):
                continue  # a window is passing over it
            if f.watched.compare(self.frame.pixels) == watch.GONE:
                continue  # it is already gone again
            if any(f.size < 0.75 * h.size and _covered_by(f.lines, h.lines) > 0.6 and self._may_be_cut_off(h)
                   for h in self.hidden) or any(self._is_cut_through(h, f) for h in self.hidden):
                continue  # what sticks out from under a window: only a part of the letters, so it reads as nonsense
            old = self._reuse(f, stale)
            if old and all(abs(x - y) <= 0.2 * f.size for x, y in zip(looks.union(old.lines), looks.union(f.lines))):
                f.x, f.y, f.w, f.h, f.lines = old.x, old.y, old.w, old.h, old.lines  # in exactly the same place
                if f.look and old.look:
                    styled_like[f.uid] = old
                if old.translated == f.translated:
                    f.spot = old.spot
            for b in stale:
                b.outgoing = b.outgoing or now
            self._refresh_look(f, frame)
            new.append(f)
        self.fruitless = 0 if new else self.fruitless + 1
        if blends_in() and new:
            existing = [b.look for b in self.blocks if b.look]
            styled = [f.look for f in new]
            earlier = [self.styles.get(f.original) for f in new]
            for i, (f, e) in enumerate(zip(new, earlier)):
                if e and max(f.size, e.size) < 1.3 * min(f.size, e.size):
                    f.font_px = f.font_px or e.font_px
                    styled[i] = looks.with_style(f.look, e.size, e.color)
                    existing.append(styled[i])
            fresh = [i for i, look in enumerate(styled) if look is new[i].look]
            for i, look in zip(fresh, looks.match_styles([styled[i] for i in fresh], existing)):
                styled[i] = look
            looks.set_alignment(styled + [b.look for b in self.blocks if b.look], frame.pixels.shape[1])
            for f, look in zip(new, styled):
                old = styled_like.get(f.uid)
                f.look = looks.with_background(old.look, look) if old else look
        for b in in_doubt:
            if b.uid not in seen:
                b.misses += 1
                # The letters changed, and repeatedly there was nothing to read: it is gone
                if b.misses >= (3 if self._is_busy(b, now) or b.watched.text_here(self.frame.pixels) else 2):
                    self.blocks = [o for o in self.blocks if o is not b]
                    self._hide(b, now)
        by_id = {b.uid: b for b in self.blocks}
        # The first words of a caption stay if they are being translated already: that is better than nothing
        gone = {uid for f in new for uid in f.replaces if uid in by_id and not by_id[uid].translated and
                not (self.subtitles and self._goes_on(by_id[uid], f) and self._is_asked(by_id[uid]))}
        self.blocks = [b for b in self.blocks if b.uid not in gone] + new
        for f in new:
            if f.translated:
                self._swap_in(f)
        self.hidden = [h for h in self.hidden if h.hidden_since > now or
                       not any(_same_text(h.original, f.original) for f in new)]
        # Parts of a text that was half covered are of no use once all of it has been read
        whole = [r for b in self.blocks if not b.outgoing for r in b.lines]
        self.hidden = [h for h in self.hidden if h.hidden_since > now or _covered_by(h.lines, whole) < 0.7 or
                       any(_covered_by(b.lines, h.lines) > 0.8 for b in self.blocks if _covered_by(h.lines, b.lines) > 0.5)]
        self.dirty |= any(f.translated for f in new) or (self._in_box() and bool(self.hidden))
        if self._in_box():  # the box isn't on top of the text, so it only changes when the new text is known
            self.hidden = [h for h in self.hidden if h.hidden_since > now]

    def _refresh_look(self, f, frame):
        """A window may have faded out since `frame` was read. The cover needs the colors that are there now."""
        if f.look is None or frame is self.frame or f.look.patch is not None and not self.was_calm or \
                not f.watched.is_at(self.frame.pixels, 0, 0):
            return
        area = watch.clip(f.watched.rect, frame.pixels)
        if np.percentile(watch.difference(watch.cut(frame.pixels, area), watch.cut(self.frame.pixels, area)), 95) <= 3:
            return
        look = looks.read_look(self.frame.rgb, f.lines, f.size, f.vertical)
        if look:
            look.letters = None
            f.look = look

    def _may_be_cut_off(self, h) -> bool:
        """Subtitles come and go by themselves, and the next one may repeat a word of the last. Elsewhere, a part of
        a hidden text is usually what sticks out from under a window."""
        return not self.subtitles or bool(h.on_top_changed) and h.on_top_changed > h.hidden_since - COVER_TIME

    def _is_asked(self, b) -> bool:
        return any(b.original in texts for texts in self.translating)

    @staticmethod
    def _goes_on(b, f) -> bool:
        """Whether `f` is the text of `b` with more words at the end."""
        start, text = _only_letters(b.original), _only_letters(f.original)
        return 0 < len(start) < len(text) and text.startswith(start)

    def _continue_line(self, f, parts):
        """A caption that grows word by word. Remember since when, so it isn't kept waiting until it is complete."""
        for b in parts:
            if self._goes_on(b, f):
                f.first_seen = f.read_at if b.translated else b.first_seen
                f.grown_from = max(f.grown_from, b.shown_at or b.grown_from)
                f.font_px = b.font_px or b.spot.px

    def _was_misread(self, f, parts, previous) -> bool:
        """Subtitles are translated after one reading. If the next two agree with each other but not with that one,
        it was wrong."""
        if not self.subtitles or len(parts) != 1 or parts[0].confirmed:
            return False
        b, letters = parts[0], _only_letters(f.original)
        if _same_letters(f.original, b.original):
            b.confirmed = f.read_at - b.read_at >= CONFIRM_AFTER  # not still in the same moment of fading in
            return False
        f.confirmed = any(_only_letters(text) == letters and _covered_by(f.lines, lines) > 0.5
                          for text, lines in previous)
        return f.confirmed

    def _has_new_number(self, b, f, frame, previous) -> bool:
        """One digit can look so much like the next that _follow sees no difference. The OCR may misread a digit too,
        so it is only believed if that character did change a little. Over a video, where that can't be told, it has
        to read the same number twice."""
        if not b.translated or _numbers(f.original) == _numbers(b.original) or \
                len(_compact(f.original)) != len(_compact(b.original)) or \
                not _same_text(f.original, b.original, ignore_numbers=True):
            return False
        return b.watched.character_changed(frame.pixels) or self._is_busy(b, frame.taken_at) and not self.subtitles and \
            any(_compact(text) == _compact(f.original) and _covered_by(f.lines, lines) > 0.5 for text, lines in previous)

    @staticmethod
    def _continues(b, f) -> bool:
        """Whether a line of `f` is longer than the line of `b` that it contains, as when it is being typed."""
        i = 1 if b.vertical else 0
        for r in b.lines:
            line = next((o for o in f.lines if _covered_by([r], [o]) > 0.5), None)
            if line and line[i + 2] - line[i] > r[i + 2] - r[i] + 0.8 * b.size:
                return True
        return False

    @staticmethod
    def _reads_the_same(b, f) -> bool:
        """The letters of `b` look different now, but do they still say the same? A small difference may be a
        mistake by the OCR, so it only counts when it was read twice."""
        def shape(text):
            return re.sub(r"\d+", "0", _only_letters(text))
        if not _same_letters(f.original, b.original):
            if shape(f.original) == shape(b.original) or b.other == f.original or \
                    not _same_text(f.original, b.original, ignore_numbers=True):
                return False  # another number, or really another text
            b.other, b.misses = f.original, 0
            return True
        f.watched.learn(b.watched)
        b.watched, b.doubt_since, b.misses, b.other = f.watched, 0.0, 0, ""
        return True

    def _has_grown(self, f, covered, parts, again, now):
        """Whether characters were added to known text. The OCR alone isn't proof: it often sees one more or less."""
        if any(_same_letters(f.original, b.original) for b in parts):
            return False
        if any(b.translated and _same_text(f.original, b.original) for b in parts) and not again:
            return False
        length = sum(max(r[2] - r[0], r[3] - r[1]) for r in f.lines)
        if (1 - covered) * length < 0.8 * f.size:
            return False
        if self.subtitles and any(self._goes_on(b, f) for b in parts):
            return True
        if any(self._is_busy(b, now) for b in parts):
            return again
        return any(self._changed_nearby(b) for b in parts)

    def _changed_nearby(self, b):
        rect, pixels = b.nearby
        return watch.area_changed(pixels, watch.cut(self.frame.pixels, rect))

    def _reuse(self, f, stale):
        """Text that was translated before, also when it now has other numbers in it, isn't translated again.
        Returns the block whose translation was used."""
        old = [b for b in stale + self.hidden if b.translated]
        same = next((b for b in old if f.original == b.original), None) or \
            next((b for b in old if _only_letters(f.original) == _only_letters(b.original) and
                  _numbers(f.original) == _numbers(b.original)), None) or \
            next((b for b in self.hidden if b.translated and _same_text(f.original, b.original)), None)
        if same:
            f.original, f.translated = same.original, same.translated
            f.hides, f.font_px = same.hides, same.font_px or same.spot.px
            return same
        for b in old:
            if _same_text(f.original, b.original, ignore_numbers=True) and _numbers(f.original) != _numbers(b.original):
                f.translated = _swap_numbers(b.original, f.original, b.translated) or ""
                if f.translated:
                    f.font_px = b.font_px or b.spot.px
                    if b in stale and len(f.translated) == len(b.translated):
                        f.spot = replace(b.spot, text=f.translated)  # exactly where the last number was
                    return b
        f.translated = self.cache.get(self._key(f.original), "")
        return None

    def _swap_in(self, block):
        """A finished translation takes the place of the ones for the parts it consists of."""
        block.settled = True
        # When one text turned into several, they all have to be ready before the old translation goes
        block.waits = any(not b.translated and not b.failed and set(b.replaces) & set(block.replaces) and
                          block.uid not in b.replaces for b in self.blocks if b is not block)
        block.shown_at = block.shown_at or time.perf_counter()
        if block.replaces and not block.waits:
            before = next((b for b in self.blocks if b.uid in block.replaces and b.translated == block.translated and
                           self._starts_alike(b, block)), None)
            if before:  # the OCR only saw a character more or less, so nothing should move
                block.spot = before.spot
                if block.look and before.look:
                    block.look = replace(looks.with_background(before.look, block.look), lines=block.look.lines)
            self.blocks = [b for b in self.blocks if b.uid not in block.replaces]
            block.replaces = ()

    @staticmethod
    def _is_part_of(f, h) -> bool:
        """Whether `f` is what can still be seen of the hidden text `h`, in the same place."""
        part, whole = _only_letters(f.original), _only_letters(h.original)
        i = 1 if h.vertical else 0

        def length(b):
            return sum(r[i + 2] - r[i] for r in b.lines)
        return bool(h.translated) and length(f) < length(h) - 0.4 * h.size and _covered_by(f.lines, h.lines) > 0.7 and \
            (part in whole or _same_text(f.original, h.original) or
             difflib.SequenceMatcher(None, part, whole).find_longest_match().size >= 0.6 * len(part))

    def _is_cut_through(self, h, f) -> bool:
        """Whether `f` is what sticks out of the hidden text `h` above, below or beside the edge of a window that
        cuts through its letters."""
        if _covered_by(f.lines, h.lines) <= 0.6 or _same_letters(f.original, h.original):
            return False
        i, x, y = (0 if h.vertical else 1), self.area["left"], self.area["top"]  # i: across the direction of the text
        line, own = looks.union(f.lines), self._windows_over(f, self.frame.windows)[0]
        for handle, rect in self._windows_over(h, self.frame.windows)[0]:
            if own and handle == own[-1][0]:
                return False  # the window that the text is in
            w = watch.shifted(rect, -x, -y)
            if min(w[3 - i], line[3 - i]) - max(w[1 - i], line[1 - i]) < 0.5 * h.size:
                continue  # it only covers another part of the line
            for r in h.lines:
                edge = 0.1 * (r[i + 2] - r[i])
                if any(r[i] + edge < w[side] < r[i + 2] - edge for side in (i, i + 2)):
                    return True
        return False

    @staticmethod
    def _starts_alike(a, b):
        return all(abs(x - y) <= 0.3 * b.size for x, y in zip(looks.union(a.lines)[:2], looks.union(b.lines)[:2]))

    # ---- translating ----

    def _is_settled(self, b):
        if self.subtitles:
            return self._is_line_ready(b)
        if not b.settled and self.frame.taken_at - b.read_at >= SETTLE:
            b.settled = not self._changed_nearby(b)  # otherwise it has to be read the same way twice, see _merge
        return b.settled

    def _is_line_ready(self, b):
        """Subtitles are translated at once. Only text that is growing right now waits a little, so that its
        translation isn't rewritten at every word."""
        now = self.frame.taken_at
        if self.effective_engine() not in (Offline.NAME, LocalAI.NAME):  # online services limit how often they answer
            return now - b.read_at >= GROWING
        if b.grown_from:
            return now - b.grown_from >= PARTS_EVERY or now - b.read_at >= GROWING
        # One or two characters may be the start of a line that is being typed
        moving = self.restless is not None and (self.restless > 0.05).mean() > 0.5
        return len(_only_letters(b.original)) > 3 or moving or now - b.first_seen >= GROWING or \
            not self._changed_nearby(b)

    def _translate_if_needed(self):
        several = self.effective_engine() == Offline.NAME
        ready = {b.original: b.early for b in self.blocks if b.early and not b.translated and not b.doubt_since and self._is_settled(b)}
        if ready:
            self._translated(ready)
        if len(self.translating) >= (AT_ONCE if several else 1) or time.perf_counter() < self.blocked_until:
            return
        waiting = [b for b in self.blocks if not b.translated and not b.failed and
                   not b.doubt_since and self._is_settled(b)]
        if self.subtitles:
            replaced = {uid for b in self.blocks for uid in b.replaces}
            waiting = [b for b in waiting if b.uid not in replaced and not b.outgoing]
        elif several:
            # The offline translator can start before a text has been read a second time. Text that is being typed waits
            by_id = {b.uid: b for b in self.blocks}
            waiting += [b for b in self.blocks if not (b.translated or b.early or b.failed or b.doubt_since or b.settled or b.outgoing)
                        and all(by_id[uid].translated for uid in b.replaces if uid in by_id)]
        if several:
            waiting = [b for b in waiting if not self._is_asked(b)]
        if not waiting:
            return
        self._note_nearby(waiting, [(b.original, b.x, b.y, b.w, b.h) for b in self.blocks])
        if self.effective_engine() == Offline.NAME:
            waiting = waiting[:OFFLINE_AT_ONCE]
        texts = list(dict.fromkeys(b.original for b in waiting))
        self.translating.append(texts)
        logger.info(f"Translate: {len(waiting)} new text block(s), sent as one request", extra=CONSOLE_ONLY)
        self._start(1, self._translate_all, texts, self.generation)

    def _translate_all(self, texts, generation):
        def ready(answers):
            self.answers.put((generation, "ready", (answers,)))
        if self.pools and self.effective_engine() != Offline.NAME:
            time.sleep(max(0.0, MIN_REQUEST_GAP - (time.perf_counter() - self.last_request_time)))
        self.on_ready = lambda text, translated: ready({text: translated})
        ready(dict(zip(texts, self._translate(texts))))
        return texts

    def _translated(self, answers):
        problem = next((t for t in answers.values() if t.startswith("⚠")), "")
        if problem != self.banner:
            self.banner = problem
            self.dirty = True
        if problem:
            return
        done = []
        for b in self.blocks + self.hidden:
            if b.original in answers and not b.translated and not b.doubt_since:
                if not self.subtitles and not b.settled and answers[b.original]:
                    b.early = answers[b.original]  # shown as soon as it is certain, see _translate_if_needed
                    continue
                b.translated = answers[b.original]
                b.failed = not b.translated
                if b.translated:
                    done.append(b)
        for b in done:
            if not b.hidden_since:
                self._swap_in(b)
                self.dirty = True
        self._note_recent(done)

    # ---- showing ----

    @staticmethod
    def _in_box():
        return config.translate_area == "region" and config.translate_display == "box"

    def _show(self):
        for b in [b for b in self.blocks if b.waits]:
            self._swap_in(b)
            self.dirty |= not b.waits
        blocks = [b for b in self.blocks if b.translated and not b.waits]
        if self._in_box():
            blocks = sorted(blocks + [b for b in self.hidden if b.translated], key=lambda b: (round(b.y, 2), b.x))
            if not blocks and not self.banner:
                self.empty_since = self.empty_since or time.perf_counter()
                if not config.translate_hide_when_empty or time.perf_counter() - self.empty_since < 1.0:
                    return
            else:
                self.empty_since = None
        if not self.dirty:
            return
        self.dirty = False
        if self.banner:
            blocks = [TranslatedBlock("", self.banner, 0, 0, 1, 0.1)] + blocks
        self.shown_frame = self.frame
        for b in blocks:
            if b.look:  # it should look the same when it comes back
                self.styles[b.original] = Style(b.look.size, b.look.color, b)
                self.styles.move_to_end(b.original)
        while len(self.styles) > CACHE_SIZE:
            self.styles.popitem(last=False)
        self.signals.result.emit(self.area, blocks)

    def _cannot_read_korean(self, area) -> bool:
        """Japanese-only OCR engines turn Korean into nonsense Japanese. If the user chose Korean, say so instead
        of translating that. With Auto-detect the text may be Japanese, so it's only mentioned once."""
        backend, warning = self.ocr_processor.ocr_backend, ""
        source = config.translate_source_lang
        if source in ("ko", "auto") and getattr(backend, "reads_korean", None) is False:
            advice = f"{display_name(backend.NAME)} can't read Korean. "
            if config.ocr_provider == DEFAULT_PROVIDER:  # this engine is only filling in
                advice += "Chrome Screen AI can, but it couldn't be loaded. Restart Moji to try again."
            else:
                advice += "Choose Chrome Screen AI under OCR Engine in Settings > General."
            if source == "ko":
                warning = f"⚠ {advice}"
            elif backend.NAME not in self.told_about:
                self.told_about.add(backend.NAME)
                self.signals.notice.emit(advice)
        if warning != self.warning:
            self._clear()  # also reads the screen again if it hasn't changed
            self.area, self.warning = area, warning
            self.signals.result.emit(area, [TranslatedBlock("", warning, 0, 0, 1, 0.1)] if warning else [])
        return bool(warning)

    @staticmethod
    def effective_engine():
        """Free Google can't keep up with a whole screen, so that uses Microsoft (also free, also online).
        Offline is never picked for Google users automatically: its first use is a download of several GB."""
        if config.translate_engine not in ENGINES:
            return MicrosoftFree.NAME
        if config.translate_area != "region" and config.translate_engine == GoogleFree.NAME:
            return MicrosoftFree.NAME
        if config.translate_engine == LocalAI.NAME and not config.local_ai_enabled:
            return Offline.NAME
        return config.translate_engine

    def _note_nearby(self, blocks, found):
        """Find what else is on the screen near each new text. A menu label is clearer next to the others."""
        self.nearby = dict(list(self.nearby.items())[-50:])  # earlier texts may still be waiting for their turn
        for b in blocks:
            self.nearby.pop(b.original, None)
            others = [(abs(b.x + b.w / 2 - x - w / 2) + abs(b.y + b.h / 2 - y - h / 2), text)
                      for text, x, y, w, h in found if text != b.original]
            self.nearby[b.original] = [text for _, text in sorted(others)[:NEARBY_TEXTS]]

    def _note_recent(self, blocks):
        """Dialogue and subtitles appear a line or two at a time. A whole new screen isn't an earlier line."""
        if len(blocks) > 2:
            self.recent.clear()
            return
        for b in blocks:
            if b.translated and not b.translated.startswith("⚠") and len(_compact(b.original)) > 3:
                if self.recent and _only_letters(b.original).startswith(_only_letters(self.recent[-1][0])):
                    self.recent.pop()  # the first words of the same caption
                self.recent.append((b.original, b.translated))

    def _context(self, text) -> str:
        return describe_context(text, list(self.recent), self.nearby.get(text, ()))

    def _key(self, text):
        return self.effective_engine(), config.translate_source_lang, config.translate_target_lang, text

    def _translate(self, texts):
        engine_name, src, tgt = self.effective_engine(), config.translate_source_lang, config.translate_target_lang
        keys = [(engine_name, src, tgt, t) for t in texts]
        missing = [t for k, t in zip(keys, texts) if k not in self.cache]
        if missing:
            api_key = {"DeepL (your API key)": config.deepl_api_key,
                       "Google Cloud (your API key)": config.google_cloud_api_key}.get(engine_name, "")
            if src == "auto" and all(detect_language(t) == "ko" for t in missing):
                src = "ko"  # services left "DLC Season Pass 구매하기" as it was when they had to guess
            self.last_request_time = time.perf_counter()
            try:
                engine = get_engine(engine_name)
                engine.context = self._context  # only the offline translator uses it, so it stays on this PC
                engine.on_ready = self.on_ready
                results = engine.translate_batch(missing, src, tgt, api_key)
                self.backoff = 0
            except ModelNotReady as e:
                # First use: the offline model is downloading. Check again shortly.
                self.blocked_until = time.perf_counter() + 2
                return [f"⚠ {e}"] + [""] * (len(texts) - 1)
            except RateLimited as e:
                # Back off instead of hammering the service (which only makes the block last longer)
                self.backoff = min(max(BACKOFF_START, self.backoff * 2), BACKOFF_MAX)
                self.blocked_until = time.perf_counter() + self.backoff
                msg = (f"{e}. Pausing for {self.backoff}s, then trying again. "
                       f"Tip: a smaller box or a DeepL key avoids this.")
                logger.warning(msg)
                self.signals.error.emit(msg)
                return [f"⚠ {msg}"] + [""] * (len(texts) - 1)
            except TranslationError as e:
                logger.error(str(e))
                self.signals.error.emit(str(e))
                self.blocked_until = time.perf_counter() + 10
                return [f"⚠ {e}"] + [""] * (len(texts) - 1)
            for t, r in zip(missing, results):
                self.cache[(engine_name, config.translate_source_lang, tgt, t)] = r
            while len(self.cache) > CACHE_SIZE:
                self.cache.popitem(last=False)
        return [self.cache.get(k, "") for k in keys]
