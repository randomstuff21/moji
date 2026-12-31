# meikipop/translate/worker.py
"""Background loop for translate mode. Three things run side by side, so that none waits for another:

  - Watching (this thread, about 15 times a second): takes a screenshot and compares what is behind each
    translation. Text that is covered or moved loses its translation at once. Text that comes back or
    only moved gets it back, without reading or translating again. Only this thread changes `blocks` and `hidden`.
  - Reading: when the picture changed, the OCR reads it and _merge() works out which text is new.
  - Translating: only new text is translated, and each translation is shown as soon as it is ready.
"""
import collections
import copy
import difflib
import functools
import itertools
import logging
import queue
import re
import threading
import time
import unicodedata
import weakref
from collections import Counter, OrderedDict, deque
from concurrent.futures import Future, ThreadPoolExecutor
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
from meikipop.translate import menu_words, look as looks, watch
from meikipop.translate import modern_kanji, second_look
from meikipop.translate.offline import PARALLEL, PROMPTS_VERSION, describe_context, detect_language, offline_translator
from meikipop.translate.readings import Readings, is_certain
from meikipop.translate.remembered import remembered_translations
from meikipop.utils import full_speed, followed_window as windows_module
from meikipop.utils.followed_window import followed_window
from meikipop.utils.logger import CONSOLE_ONLY
from meikipop.screenshot import window_capture
from meikipop.utils import timings, window_order
from meikipop.utils.slow_looks import report, say, timed
from meikipop.utils.open_windows import Window, open_windows

if IS_WAYLAND:
    from meikipop.screenshot import wayland_mss_shim
    mss = wayland_mss_shim.MSSModuleShim()
else:
    import mss

logger = logging.getLogger(__name__)

MAX_JITTER = 0.15  # up to 15% of characters (at least 1) may differ if the OCR only slipped, see _may_be_a_slip
LETTERS_PER_SLIP = 30      # a text needs this many letters for one of them to be read differently and still be the same text
CACHE_SIZE = 500
RECENT_LINES = 4           # earlier lines that the offline translator gets as context
NEARBY_TEXTS = 6
MIN_REQUEST_GAP = 1.5      # seconds between two requests to an online translator, at most
WATCH_EVERY = 0.03         # seconds between two looks at the screen while translations are shown (plus the work)
IDLE_EVERY = 0.1           # the same while there are none
SETTLE_MENU = 0.2           # the same for many texts at once
SETTLE = 0.35              # text must stay the same for this long before it is translated (typewriter text)
COMPLETE_AFTER = 0.1       # text whose letters show that nothing is being added is read a second time this soon
CALM_SHARE = 0.015         # less of the picture than this changes between two looks: nothing is moving
FOLLOW_AFTER = 0.3         # look for moved text after this long, even if something else keeps moving (a video)
REMEMBER = 12              # seconds to remember hidden text, which may only be covered by a menu
SEARCH_TIME = 0.015        # seconds to spend on finding moved text before looking at the screen again
READ_AGAIN = 0.1           # when a shown text may have changed, read the screen again this soon
CUT_OFF_FOR = 3.0          # seconds that the visible rest of a half covered text isn't translated by itself
MOVES_FOR = 0.15           # seconds without moving until a window is no longer being dragged
GROWS_BY = 0.06            # an opening window still grows by up to this part of its size on each side
COVER_TIME = 1.0           # letters that change this soon after another window or tab came up are covered by it
NUDGE = 2                  # pixels that the picture is moved for a second opinion on a number
REMEMBERED_TEXTS = 200     # texts of earlier menus whose looks are kept in memory, at most
REMEMBERED_SIZE = 6        # and they take no more memory than this many screenshots, because large texts need a lot
RECALL_FOR = 1.0           # seconds after something came up in which they are compared with the screen
RECALL_TIME = 0.012        # seconds for that at each look
RECALL_TOGETHER = 4        # texts over a moving picture that look nearly the same count only if there are this many
RECALL_MENU_TIME = 0.1     # as soon as one of them is there again: the whole menu then comes back in one step
MOVING_FOR = 0.08          # seconds that a window that was moved must stand still before its picture can be trusted
GLANCE_EVERY = 0.01        # seconds between two checks of the open windows while waiting for the next look
CLOSES_FOR = 0.35         # seconds in which the text of a window that was closed can still be read while it fades out
ALERT_FOR = 0.3            # seconds to look as often as possible after a window moved: it takes a moment to be drawn
NEW_PAGE_CHANGE = 0.05     # share of the picture beside the texts that changes at once when a page is replaced
# A region drawn around subtitles is small, so it is quick to read, and its lines are gone again after a second or two
SUBTITLE_HEIGHT = 1 / 3    # a region up to this share of the screen's height counts as one for subtitles
SUBTITLE_EVERY = 0.12      # seconds between two readings while the picture behind the subtitles moves
FADED = 12                 # how much the picture around a text may change (of 255) until its colors are measured again before it is shown
CONFIRM_AFTER = 0.2        # read a new line once more after this long, because it may have been read while fading in
CONFIRM_FOR = 1.5          # after this long, what was read first stays
SUDDEN = 60                # a dot that changes this much (0-255) between two looks: not just a slowly moving picture
SUDDEN_DOTS = 40           # this many such dots, and three times as many as usual: new text or another picture
GROWING = 0.4              # a caption that got no new words for this long is complete
PARTS_EVERY = 0.7          # until then, its translation is updated this often
AHEAD_EVERY = 0.45         # and translated this often, so that the answer to the last words is there sooner
AT_ONCE = 3                # translations at the same time, so a new line never waits for the one before it
MENU = 8                   # this many texts at once are a page or a menu
JUST_NOW = 0.1              # seconds. What was found out about a text this long ago is still true
TRY_AGAIN = 0.25            # seconds until a text is looked for again in a place where nothing changed
COVER_EVERY = 0.03         # how often covers follow a moving background
COVER_TIME_PER_LOOK = 0.02  # seconds that this may take at each look, so that nothing else has to wait
STAYS_THERE = 0.3          # seconds that a text which moved a few pixels must stand still before its translation follows
ONCE_IS_ENOUGH = 0.4       # seconds that a new text stands still in the place of another one, although the OCR read it only once
LEFT = "left"               # the answer of a reading whose page was gone by the time it was done
LOOKS_UP = 0.015            # seconds after which the lookout looks at the screen, because the watching thread is still busy
STUCK = 0.04               # and after which it even looks at the same picture as that thread
FLOATS_THERE = 2           # the same for one that kept floating: a game that stutters stands still for a moment too
STILL_FOR = 0.06           # seconds without any change before a text that was covered is shown again
CAPTURES_LOST = 20        # so often, a capture that stopped is started again
DIALOG_EVERY = 0.15        # seconds between two looks for a menu or dialog that belongs to the chosen window
NO_PICTURE_AFTER = 1.0     # seconds without a first picture of a window: then it is cut out of the whole screen instead
FADES_FOR = 0.4            # seconds that a closing window may take to fade out
HOLD = 20                  # seconds to wait for the next translation before the old one is hidden anyway
STEPS_ASIDE = 0.05         # seconds, the longest that this takes at a time
ALONE = 3                  # texts on the screen, at most, for a word that comes and goes by itself
TITLE_HOLD = 0.03          # the same for a word like "Ready!" in front of the picture. The next one may be "Go!", so the old one is wrong then
WORD = 8                   # letters that such a word may have, at most. A longer one is a line of a dialogue or of subtitles
ABOVE_SUBTITLES = 0.6      # share of the picture's height. Further up, a short line in front of the picture is such a word
UNREAD = 3                 # readings in a row that find nothing where such a word should be, until it is gone whatever the pixels say
UNSURE_HOLD = 1.0          # the same if it isn't even known what the next text says
TOGETHER = 3               # this many texts that go within PAGE_TURNS_IN seconds: that is another page, and not the next line
SLOW_PAGE = 1.0            # seconds to translate a page. Longer ones are why Moji offers an online translator, see offer_online
TOGETHER_FOR = 0.9         # seconds that the translations of a new page wait for each other, so that they come up in one step
STRAGGLERS = 0.7           # after that, the ones that took longer come up in groups, this many seconds apart
KNOWN_PAGES = 60           # pages whose texts are kept, so that all of a page can come back without reading it
PAGE_TURNS_IN = 0.4        # a menu may fade or slide away, so its texts don't all go in the same picture
OFFLINE_AT_ONCE = PARALLEL  # texts given to the offline translator together, as many as it works on at the same time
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


_numbers_of_blocks = itertools.count(1)


@dataclass(eq=False)  # each one is only equal to itself. Comparing all the fields, pictures too, takes long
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
    readings: int = 0           # how often the screen was read since then without making it certain
    guessed: bool = False       # it only looks much like it did earlier, over a moving picture: the next reading must agree
    settled: bool = False       # not being typed or changed any more, so it may be translated
    nearby: object = field(default=None, repr=False)    # (rect, pixels) where more of it would appear
    uid: int = field(default_factory=_numbers_of_blocks.__next__)  # stays the same in copies of the block
    replaces: tuple = ()        # uids of blocks that are shown until this one is translated
    busy_since: list = field(default_factory=list, repr=False)  # times when the background moved
    doubt_since: float = 0.0    # its letters changed then. It stays until the screen has been read again
    misses: int = 0             # how often that found no text here
    unread: int = 0             # readings in a row that found nothing here, whether or not the letters seem to be there
    other: str = ""             # a slightly different text that was read here since then
    outgoing: float = 0.0       # other text is here since then: this only stays until that is translated
    floats: bool = False        # it kept moving to and fro before it stood still
    swayed_at: float = 0.0      # since then it stands still, a few pixels from where it was
    hidden_since: float = 0.0
    last_hidden: float = 0.0
    returning: tuple = ()       # hidden, but readable again: since when, and what it looked like at which time
    searches: int = 0           # how often it was looked for elsewhere since it was hidden
    tried: float = 0.0          # when it was last found out that it isn't back in its place
    hides: int = 0              # how often it was hidden lately: a restless text has to calm down first
    failed: bool = False        # the translator had no answer
    looked_at: float = 0.0
    look_read_at: float = 0.0      # when its whole look was read, not only what is behind it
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
    caption: bool = False       # subtitles only: more words may come up behind the translation at any moment
    first_seen: float = 0.0     # subtitles only: when the first words of it were read
    grown_from: float = 0.0     # subtitles only: when the shorter text that it continues was shown
    shown_at: float = 0.0
    early: str = ""             # the translation, while it isn't certain yet that the text was read correctly
    checked: tuple = ()         # (when, what) was found out about whether it is still there, see _is_there
    released: bool = False      # it may be shown: the translations of a page come up together
    waits: bool = False         # translated, but another part of the text that it replaces isn't yet

    @property
    def shown(self):
        return bool(self.translated) and self.released and not self.waits and not self.hidden_since

    @property
    def host(self):
        """The window that the text is in. None if that isn't known."""
        return self.on_top[0][-1][0] if self.on_top and self.on_top[0] else None

    @property
    def host_rect(self):
        """Where in the area that window was."""
        return self.on_top[0][-1][1] if self.on_top and self.on_top[0] else None


class Style:
    """How a text was shown, without its pictures. The overlay fills in the font size a moment later."""

    def __init__(self, size, color, block):
        self.size, self.color, self.font_px = size, color, block.font_px
        self.slant, self.bold = getattr(block.look, 'slant', 0.0), getattr(block.look, 'bold', False)
        self._block = weakref.ref(block)

    def update(self):
        block = self._block()
        if block:
            self.font_px = block.font_px or self.font_px


class Frame:
    """One screenshot."""

    def __init__(self, shot, taken_at, windows=(), area=None):
        self.shot, self.taken_at, self.windows, self.area = shot, taken_at, windows, area
        self.pixels = np.frombuffer(shot.raw, np.uint8).reshape(shot.height, shot.width, 4)
        self.dots = np.ascontiguousarray(self.pixels[2::5, 2::5, :3])  # enough to notice any new text, and quick
        self._made = {}
        self.known = ()  # (text, lines) of what is on the screen already, so _block needn't look at it closely
        self.texts = ()  # the same without places, with what is hidden or not settled yet
        self.shown = ()  # (text, lines, whether it is translated, whether it is certain) when the reading started
        self.agreed = set()  # texts that were read the same way in two different cuts of this picture
        self.in_doubt = []  # places of texts whose letters looked different when the reading started
        self.disputed = []  # places that were read differently than before, but not certainly
        self.unclear = []  # lines whose number was read differently each time
        self.looked_closer = False  # `found` are only a few texts that were read again, see _look_closer
        self.measured = False  # `found` are only texts that were measured later, see _measure_again
        self.read_twice = False  # whether everything that isn't in `agreed` read differently the second time
        self.doubtful = None  # (picture, OCR engine, paragraphs) of a menu, for _look_closer
        self.nudge = 0  # how many pixels to the left the OCR gets to see it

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
    slow = pyqtSignal()       # a game or another program slows the offline translator down
    page_was_slow = pyqtSignal()  # some pages took long to translate on this PC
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
    """The rect to translate: the dragged region, one window, or a whole screen."""
    if config.translate_area == "region":
        return parse_region(config.translate_region)
    if config.translate_area == "window":
        return followed_window.area()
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


@functools.lru_cache(4096)  # every text of a page is compared with all others, over and over
def _compact(text: str) -> str:
    return re.sub(r"\s+", "", text)


def _clean(text: str) -> str:
    """Fix OCR'd long-vowel dashes and join line breaks (Korean lines get a space, Japanese and Chinese don't)."""
    text = normalize_long_vowels(text)
    text = re.sub(rf'(?<=[{JOINED}])\s*\n\s*(?=[{JOINED}])', '', text.strip())
    return re.sub(r'\s*\n\s*', ' ', text)


@functools.lru_cache(4096)
def _numbers(text: str) -> tuple:
    return tuple(re.findall(r"\d+", unicodedata.normalize("NFKC", text)))


def _has_source_text(text: str, source="auto") -> bool:
    """False for things like '10:02', '36' or 'NVIDIA DLSS', which need no translation, and for another script than the
    language that the user chose: the OCR sometimes sees a Korean letter in a drawing."""
    letters = {"ko": r"[\u3400-\u9fff\uac00-\ud7af]", "ja": r"[\u3041-\u30fa\u3400-\u9fff]",
               "zh": r"[\u3041-\u30fa\u3400-\u9fff]"}.get(source, r"[\u3041-\u30fa\u3400-\u9fff\uac00-\ud7af]")
    return bool(re.search(letters, text))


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


@functools.lru_cache(8192)
def _same_text(a: str, b: str, ignore_numbers: bool = False) -> bool:
    """Whether they say the same, so that the translation of one is right for the other. In a short text, one other letter is
    another text: \u5355\u4eba\u6e38\u620f is "Single Player" and \u591a\u4eba\u6e38\u620f "Multiplayer". Only a long sentence may have a slip of the OCR in it."""
    x, y = _only_letters(a), _only_letters(b)
    if ignore_numbers:
        x, y = re.sub(r"\d+", "0", x), re.sub(r"\d+", "0", y)
    elif _numbers(a) != _numbers(b):
        return False
    return x == y and bool(x) or _nearly_equal(x, y, max(len(x), len(y)) // LETTERS_PER_SLIP)


def _nearly_equal(a: str, b: str, allowed: int) -> bool:
    """Whether at most this many letters are different."""
    if not allowed or abs(len(a) - len(b)) > allowed or len(set(a) - set(b)) > allowed:
        return False  # a menu has a thousand pairs of texts, so most of them must be told apart quickly
    ops = difflib.SequenceMatcher(None, a, b).get_opcodes()
    return sum(max(i2 - i1, j2 - j1) for tag, i1, i2, j1, j2 in ops if tag != "equal") <= allowed


@functools.lru_cache(8192)
def _may_be_a_slip(a: str, b: str, ignore_numbers: bool = False) -> bool:
    """Whether the OCR may have read the same letters a little differently. Only for two readings of the same place, where the
    picture or another reading decides. It never says that a translation is right, see _same_text. A changed number is a
    real change (unless ignore_numbers)."""
    a, b = _compact(a), _compact(b)
    if ignore_numbers:
        a, b = re.sub(r"\d+", "0", a), re.sub(r"\d+", "0", b)
    elif _numbers(a) != _numbers(b):
        return False
    if a == b:
        return True
    allowed = max(1, int(MAX_JITTER * max(len(a), len(b))))
    if min(len(a), len(b)) < 3:
        return False
    x, y = _without_latin(a), _without_latin(b)
    if len(x) == len(y) and 1 < len(x) < len(a) and sum(p != q for p, q in zip(x, y)) > max(1, len(x) // 3):
        return False  # "SuperTuxKart 帮助" and "SuperTuxKart 选项": the name of the game says nothing
    return _nearly_equal(a, b, allowed)


@functools.lru_cache(4096)
def _without_latin(text: str) -> str:
    return re.sub(r"[\W\da-zA-Z_]+", "", text)


@functools.lru_cache(4096)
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
    for x0, y0, x1, y1 in lines:
        total += max(0, x1 - x0) * max(0, y1 - y0)
        for b in others:
            if b[1] < y1 and b[3] > y0 and b[0] < x1 and b[2] > x0:
                shared += (min(x1, b[2]) - max(x0, b[0])) * (min(y1, b[3]) - max(y0, b[1]))
    return min(1.0, shared / total) if total else 0.0


def _has_extra_dots(b, f) -> bool:
    """Whether what isn't translated yet was only read with punctuation that isn't there in the newer reading."""
    return not b.translated and len(_compact(f.original)) < len(_compact(b.original)) and len(_only_letters(f.original)) > 1 and \
        _only_letters(f.original) == _only_letters(b.original)


def _looks_alike(b, page) -> bool:
    """Whether a label has the colors of most others on its page. If not, a highlight probably lay on it when it was read."""
    if b.look is None:
        return True
    others = [o.look for o in page if o is not b and o.look is not None]
    alike = sum((o.patch is None) == (b.look.patch is None) and looks.color_distance(o.color, b.look.color) <= 60 for o in others)
    return alike >= 0.5 * len(others)


class TranslateWorker(threading.Thread):
    def __init__(self, shared_state, ocr_processor):
        super().__init__(daemon=True, name="TranslateWorker")
        self.shared_state = shared_state
        self.ocr_processor = ocr_processor
        self.signals = TranslateSignals()
        self.cache = OrderedDict()
        self.not_saved = set()  # texts that have no translation from an earlier session
        self.recent = deque(maxlen=RECENT_LINES)  # (original, translation) of the latest lines
        self.of_a_screen = set()  # texts that came up together, such as a menu: those are no earlier lines
        self.nearby = {}  # text -> other texts on the screen, the closest first
        self.told_about = set()  # OCR engines the user was told can't read Korean
        self.helpers = None  # threads that work out the looks of many texts
        self.pools = None  # the threads for reading and translating. Without them, _tick does everything itself
        self.answers = queue.Queue()  # what those threads found out, for the watching thread
        self.generation = 0
        self.titles = {}         # window -> (its title, when that changed lately)
        self.alert_until = 0.0   # a window moved or came up just now
        self.wants_reset = False
        self.on_ready = None  # is told about each translation as soon as it is ready
        self._sct = None
        self._capture = None      # (window, window_capture.Capture, since when) while only one window is read
        self._shot = None         # its latest picture
        self.dialog = 0.0, False  # when it was looked for last, and whether there is one
        self.capture_lock = threading.RLock()  # the lookout looks at the window too
        self.at_full_speed = False  # see utils/full_speed.py
        self.look_began = 0.0     # when the look that is going on now started
        self.began_at = 0.0       # the same, but only until it knows what is gone. Nothing may slow that down
        self.on_screen = []       # what is shown now
        self.jumped_at = 0.0      # when nearly the whole picture changed last
        self.looked_out = None    # the last picture that both threads looked at, see _take_off
        self.left_at = 0.0        # when the lookout saw another page and took the translations off the screen
        self._no_capture = set()  # windows that can't be captured by themselves
        self.captures_lost = 0    # how often a capture that worked has stopped
        self.away = False         # the chosen window is minimized, so nothing is shown
        self._clear()

    def reset(self):
        """Forget what's on screen, so the next scan translates again."""
        if self.is_alive() and threading.current_thread() is not self:
            self.wants_reset = True  # the watching thread does it, so nothing changes under its feet
        else:
            self._clear()

    def _clear(self):
        self.wants_reset = False
        self.not_completed = Counter()  # texts that could not be read any better, see _completed
        self.looked_at = []      # (when, which text) was looked at more closely, see _look_closer
        self.generation += 1     # answers that are still on their way no longer count
        self.area = None
        self.frame = None        # the latest screenshot
        self.shown_frame = None  # the one that the translations on the screen belong to
        self.read_frame = None   # the one that was read last
        self.read_of = 0.0       # when that picture was taken. Stays known when read_frame doesn't count any more
        self.changed_since = 0.0
        self.last_read_end = 0.0
        self.read_took = 0.0
        self.usual_share = 0.0   # how much of the screen changes from one look to the next, lately
        self.changed_at = None   # when each part of the screen changed last
        self.tried = {}          # which remembered text wasn't in its place, and when that was found out
        self.restless = None     # how often each part of the screen changes, from 0 to 1
        self.fruitless = 0       # readings in a row that found nothing new
        self.usual_changes = 0.0  # how many dots change suddenly between two looks, on average
        self.appeared_at = 0.0   # when many more did: something new came up
        self.appearances = []    # all of them in the last 3 seconds
        self.cut_at = 0.0        # when nearly everything changed at once: a menu, or another scene of a film
        self.reading = False
        self.left_in_a_row = 0   # how many pages were gone before they had been read
        self.readings = Readings()  # how often each text was read in which way
        self.reads_again = False  # at once, because the last reading was not good enough
        self.unmeasured = []     # paragraphs that _merge needs to know more about, see _measure_again
        self.nudges = False      # the next picture is moved a little, because the OCR reads the same one the same way
        self.translating = []    # the texts of each request that is on its way
        self.ahead = []          # the texts that were sent before anything else was worked out, see _ask_ahead
        self.ahead_answers = {}  # their translations
        self.small = None        # whether the area is small enough for subtitles
        self.blocks = []         # text that is on the screen now, translated or not
        self.hidden = []         # text that was, and may come back or have moved
        self.last_seen = []      # (text, lines) of the previous reading
        self.was_calm = True
        self.covers_until = 0.0
        self.measuring = {}      # uid -> (the job that finds out its colors, the ones it had before)
        self.page, self.turned_at = 0, 0.0  # goes up each time another page comes up
        self.merged_at = 0.0     # when the latest picture was taken whose texts are known
        self.released_at = 0.0   # when translations of this page came up last
        self.known_pages = OrderedDict()  # the texts and places of each page that was all translated
        self.shifts = []         # (how far, when) texts moved
        self.moves = 0
        self.in_place_since = float("inf")  # since when a picture shows everything in the place that it moved to last
        self.remembered = OrderedDict()  # (text, place) -> what was shown there earlier
        self.remembered_bytes = {}  # the same keys -> how much memory each takes
        self.engine_kept_at = 0.0
        self.told_slow, self.slow_pages = False, 0
        self.engine_known = None, 0.0, ""
        self.recall_from = 0     # whose turn it is when there was no time for all of them
        self.text_at = 0.0       # when text was last found
        self.dirty = False       # what is shown must be updated
        self.banner = ""         # a problem to tell the user about
        self.styles = OrderedDict()  # text -> the Style it was last shown with
        self.recent.clear()
        self.of_a_screen = set()
        self.nearby = {}
        self.empty_since = None
        self.on_screen, self.left_at = [], 0.0
        self.window = None         # the only one that is translated, if one was chosen
        self.moved_at = 0.0        # when it moved last
        self.open_windows = {}     # id -> rect in the area
        self.moved_windows = {}    # id -> when it was last seen moving
        self.closed_windows = []   # (when, rect) of those that were closed just now
        self.closed_texts = []   # (when, what) the texts that were in a window that was closed
        self.told_closed = False
        self.warning = ""  # shown instead of translations, because the OCR engine can't read the language
        self.last_request_time = 0.0
        self.asked_at = 0.0
        self.blocked_until = 0.0
        self.backoff = 0
        self.failed_at = 0.0

    def run(self):
        logger.debug("Translate thread started.")
        looks.step_aside = self._step_aside
        self.watching = threading.get_ident()
        self.pools = ThreadPoolExecutor(1, "TranslateRead"), ThreadPoolExecutor(AT_ONCE, "TranslateText")
        self.helpers = ThreadPoolExecutor(3, "TranslateLooks")
        full_speed.this_thread_first()
        threading.Thread(target=self._look_out, name="TranslateLookout", daemon=True).start()
        while self.shared_state.running:
            started = time.perf_counter()
            try:
                waiting = followed_window.waits_for_game
                area = get_translate_area() if (config.translate_enabled and config.is_enabled) else None
                if waiting and area and config.translate_area == "window":
                    self.signals.notice.emit(f"Translating {followed_window.name}. Not your game? Click Window on the bar.")
                if bool(area) != self.at_full_speed:
                    self.at_full_speed = bool(area)
                    full_speed.ask(self.at_full_speed)
                if not area:
                    self._nothing_there()
                    time.sleep(0.03 if self.away else 0.1 if config.translate_area == "window" else 0.3)
                    continue
                self._keep_engine_ready()
                self.look_began = self.began_at = started
                try:
                    self._tick(area)
                finally:
                    self.look_began = self.began_at = 0.0
                report()
            except Exception:
                if not self.shared_state.running:
                    break  # Moji is closing, and the overlay is gone already
                logger.exception("Error in translate loop. Continuing...")
                self._start_over()
                time.sleep(0.2 if started - self.failed_at > 10 else 1)
                self.failed_at = started
            moving = started - self.appeared_at < 2
            pause = WATCH_EVERY if self.blocks or self.hidden or self.reading or moving else IDLE_EVERY
            took = time.perf_counter() - started
            if not self._is_filling() and any(b.look and b.look.patch is not None and len(b.busy_since) >= 3 for b in self.blocks):
                pause = max(pause - took, 0.01)  # the covers have to keep up with what moves behind them
            if self._capture:  # the page may turn at any moment, and then every picture counts
                self._pause(max(pause - took, min(took * 0.3, 0.01), 0.006))
            else:
                self._pause(max(pause, took * 0.5))  # leave time for a slow PC's other work
        self._close_capture()
        for pool in (*self.pools, self.helpers):
            pool.shutdown(wait=False, cancel_futures=True)

    def _step_aside(self):
        """Working out the colors of a page that was just read keeps Python busy, and then every look at the screen takes three
        times as long. If the page turns at that moment, the old translations stay too long. So looking goes first, but only until
        it is known what is gone: a whole menu would otherwise wait half a second for its colors."""
        if threading.get_ident() != self.watching:
            until = time.perf_counter() + STEPS_ASIDE
            while self.began_at and self.on_screen and time.perf_counter() < until:
                time.sleep(0.001)

    def _start_over(self):
        """After an error. Whatever caused it may be among the texts that are known, and then it would come again at every look,
        while the old translations stay on the screen."""
        self._close_capture()
        self.remembered.clear()
        self.remembered_bytes.clear()
        self._clear()
        self.signals.result.emit({}, [])

    def _pause(self, seconds):
        """Wait for the next look, but not when another window comes up in front of a text."""
        end = time.perf_counter() + seconds
        while (now := time.perf_counter()) < end:
            time.sleep(min(GLANCE_EVERY, end - now))
            if not self.answers.empty():
                return
            if self.blocks and self.frame and self.area:
                if self.window and get_translate_area() != self.area:
                    return  # its translations go with it
                if self._capture:
                    continue  # nothing can lie over it there
                windows = open_windows()
                if any(self._windows_over(b, windows) != b.on_top for b in self.blocks):
                    self.alert_until = time.perf_counter() + ALERT_FOR
                if time.perf_counter() < self.alert_until:
                    return

    def _keep_engine_ready(self):
        if self.effective_engine() == Offline.NAME and time.perf_counter() - self.engine_kept_at > 1:
            self.engine_kept_at = time.perf_counter()
            self.helpers.submit(offline_translator.keep_ready)  # it looks at files, which can take a moment

    # ---- one round ----

    def _nothing_there(self):
        """Translate mode is off, or the chosen window is minimized or closed."""
        if config.translate_enabled and config.is_enabled and config.translate_area == "window" and self.window and \
                self.window == followed_window.id and followed_window.state == windows_module.MINIMIZED and not self.wants_reset:
            if not self.away:  # everything is kept: it usually shows the same page when it is back
                self.away = True
                self.signals.result.emit({}, [])
            return
        self._close_capture()
        if self.area is not None:
            self._clear()
            self.signals.result.emit({}, [])
        closed = config.translate_enabled and config.is_enabled and config.translate_area == "window" and \
            followed_window.state == windows_module.CLOSED and not followed_window.waits_for_game
        if closed and not self.told_closed:
            self.signals.notice.emit("The window you chose is closed. Moji goes on when it is open again."
                                     if followed_window.name else "Click Window on the bar to choose one.")
        self.told_closed = closed

    @timed
    def _follow_window(self, area) -> bool:
        """The translations move together with the window that they are in. Returns whether it is still moving:
        screenshots are a little behind, so what they show then may not be where the window says it is."""
        self.window = followed_window.id if config.translate_area == "window" else None
        if not self.window:
            return False
        now = time.perf_counter()
        if self.area is not None and area != self.area:
            self.moved_at = now
            if (area["width"], area["height"]) == (self.area["width"], self.area["height"]) and not self.wants_reset:
                self.area, self.dirty = area, bool(self.blocks)
            else:  # its text may be arranged differently now
                shown = bool(self.blocks)
                self._clear()
                self.area, self.dirty = area, shown
            self._show()
        return now - self.moved_at < MOVING_FOR and self.area == area

    @timed
    def _tick(self, area):
        moving = self._follow_window(area)
        frame = self._grab_window(area)
        if frame is None and (moving or self._capture):
            return
        if self.away:
            self.away, self.dirty = False, True
        if self.wants_reset or (self.area is not None and area != self.area):
            shown = bool(self.blocks)
            self._clear()
            self.dirty = shown
        self.area = area
        if self.small is None:
            self.small = config.translate_area in ("region", "window") and area["height"] <= SUBTITLE_HEIGHT * screen_height(area)
        if self._cannot_read_korean(area):
            return
        if frame is None:
            frame = self._grab(area)
            if self.window and get_translate_area() != area:
                return  # it moved just now
        before, self.frame = self.frame, frame
        if self.left_at and frame.taken_at >= self.left_at:
            self.left_at, self.dirty = 0.0, True  # from here on, this look decides what is shown
        self._note_windows(frame)
        if before is None or frame.shot.raw != before.shot.raw:
            changed = frame.changes(before) if before else np.zeros(frame.dots.shape[:2], bool)
            calm = np.count_nonzero(changed) < CALM_SHARE * changed.size
            self._note_changes(frame, before)
            if self.restless is None or self.restless.shape != changed.shape:
                self.restless = np.zeros(changed.shape, np.float32)
            sudden = frame.sudden_changes(before)
            jumps = sudden > 10 * max(SUDDEN_DOTS, self.usual_changes)
            alone, self.jumped_at = frame.taken_at - self.jumped_at > 0.3, frame.taken_at if jumps else self.jumped_at
            if not (jumps and alone):  # another page says nothing about what always moves, but one jump after the other does
                cv2.accumulateWeighted(changed.astype(np.float32), self.restless, 0.06)
                self.usual_share = 0.9 * self.usual_share + 0.1 * float(changed.mean())
            if sudden > max(SUDDEN_DOTS, 3 * self.usual_changes):
                self.appeared_at = frame.taken_at
                self.appearances = [t for t in self.appearances if frame.taken_at - t < 3] + [frame.taken_at]
                if sudden > 10 * max(SUDDEN_DOTS, self.usual_changes):
                    # Read it before anything else is worked out, unless a film cuts to another scene all the time
                    if frame.taken_at - self.cut_at > 1 and not self.reading and not self.subtitles and \
                            getattr(self.ocr_processor.ocr_backend, "runs_locally", False) and self.pools:
                        self._start_reading(frame)
                    self.cut_at = frame.taken_at
            # One jump, such as a new picture, says little about what is usual, and the text on it may come right after
            self.usual_changes += 0.06 * (min(sudden, 2 * self.usual_changes + SUDDEN_DOTS) - self.usual_changes)
            self._follow(frame, calm, before)
        else:
            calm = True
            # What had to wait until things stand still is due now
            if self.hidden or not self.was_calm or any(b.doubt_since or b.outgoing or b.busy_since or b.outdated or
                                                       b.spot.drawn and b.around is None
                                  for b in self.blocks):
                self._follow(frame, calm, before)
        self.was_calm, self.began_at = calm, 0.0
        if self.effective_engine() == Offline.NAME and (self.appeared_at == frame.taken_at or any(b.doubt_since == frame.taken_at for b in self.blocks)):
            offline_translator.wake()
        offline_translator.stay_awake()
        self._show()
        self._read_if_needed(frame, calm)
        self._take_answers()
        self._translate_if_needed()
        self._take_answers()
        self._show()

    def _note_changes(self, frame, before):
        if before is None or self.changed_at is None or self.changed_at.shape != frame.dots.shape[:2]:
            self.changed_at = np.full(frame.dots.shape[:2], frame.taken_at)
        else:
            self.changed_at[(frame.dots != before.dots).any(axis=2)] = frame.taken_at

    def _nothing_new(self, rect, tried, now) -> bool:
        """Whether this part of the screen still looks as it did when something was looked for there."""
        if not tried or now - tried > TRY_AGAIN or self.changed_at is None:
            return False
        x0, y0, x1, y1 = (max(round(v), 0) // 5 for v in rect)
        part = self.changed_at[y0:y1 + 1, x0:x1 + 1]
        return part.size > 0 and float(part.max()) <= tried

    def _grab(self, area):
        now = time.perf_counter()
        if self.pools is None:
            with mss.mss() as sct:
                return Frame(sct.grab(area), now, open_windows(), area)
        if self._sct is None:
            self._sct = mss.mss()  # starting it each time would cost more than the screenshot
        return Frame(self._sct.grab(area), now, open_windows(), area)

    @timed
    def _grab_window(self, area):
        """A picture of only the chosen window, whatever lies over it. None if there is none: right now, if there is a
        capture, and otherwise because this window can't be read like that."""
        with self.capture_lock:
            return self._capture_window(area)

    def _capture_window(self, area):
        if not self.window or self.pools is None or self.window in self._no_capture or self._has_dialog(area):
            self._close_window_capture()
            return None
        now = time.perf_counter()
        try:
            if self._capture is None or self._capture[0] != self.window:
                shot = self._shot if self._capture is None else None  # after a restart, the last picture still counts
                self._close_window_capture()
                self._shot = shot
                self._capture = self.window, window_capture.Capture(window=self.window), now
            _, capture, since = self._capture
            frame = window_order.frame_of(self.window)
            if frame is None:
                return None
            x, y = area["left"] - frame[0], area["top"] - frame[1]
            shot = capture.latest((x, y, x + area["width"], y + area["height"]))
            if shot is None and self._shot is None and now - since > NO_PICTURE_AFTER:
                raise window_capture.Failed("no picture")
        except (window_capture.Failed, OSError) as e:
            if self._shot is not None and self.captures_lost < CAPTURES_LOST:  # it worked until now: the graphics driver started again
                self.captures_lost += 1
                logger.info("The pictures of the window stopped (%s). Moji connects to it again.", e)
                shot = self._shot
                self._close_window_capture()
                self._shot = shot  # until the new pictures come, it counts as unchanged
                return self._window_frame(area, now)
            logger.info("This window can't be captured by itself (%s). Moji cuts it out of the screen instead.", e)
            self._no_capture.add(self.window)
            self._close_window_capture()
            return None
        self._shot = shot or self._shot  # nothing was drawn since the last one
        return self._window_frame(area, now)

    def _window_frame(self, area, now):
        if self._shot is None or (self._shot.width, self._shot.height) != (area["width"], area["height"]):
            return None  # its size changes right now
        left, top = area["left"], area["top"]
        window = Window(self.window, (left, top, left + area["width"], top + area["height"]), followed_window.title)
        return Frame(self._shot, now, (window,), area)

    @timed
    def _has_dialog(self, area) -> bool:
        """Whether a menu or dialog of the chosen window lies over it. Windows counts those as other windows, and they have
        text too, so then everything is cut out of the screen."""
        now = time.perf_counter()
        if now - self.dialog[0] >= DIALOG_EVERY:
            if self.helpers and self.dialog[0]:  # asking Windows about every window sometimes takes long
                self.dialog = now, self.dialog[1]
                self.helpers.submit(lambda: setattr(self, "dialog", (now, self._find_dialog(area))))
            else:
                self.dialog = now, self._find_dialog(area)
        return self.dialog[1]

    def _find_dialog(self, area) -> bool:
        for w in open_windows():
            if w.id == self.window:
                return False
            if windows_module.belongs_to(w.id, self.window) and w.rect[0] < area["left"] + area["width"] and w.rect[2] > area["left"] and \
                    w.rect[1] < area["top"] + area["height"] and w.rect[3] > area["top"]:
                return True
        return False

    def _close_window_capture(self):
        if self._capture is not None:
            self._capture[1].close()
        self._capture = self._shot = None

    def _close_capture(self):
        self._close_window_capture()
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

    @timed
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
                self.read_took = self.last_read_end - self.read_frame.taken_at if self.read_frame else 0.0
                if answer is None:
                    self.read_frame = None  # the OCR engine isn't ready: try again
                elif answer is LEFT:
                    say("that page has gone meanwhile")
                    self.read_frame, self.reads_again = None, True
                else:
                    self._merge(*answer)
                    if self.unmeasured:
                        self.reading = True
                        self._start(0, self._measure_again, self.unmeasured, copy.copy(answer[1]), answer[2])
                        self.unmeasured = []
                    # While most of a page is new, everything has to be read a second time anyway, and that comes first
                    if answer[1].doubtful and sum(not (b.settled or b.translated or b.outgoing) for b in self.blocks) < MENU:
                        self.reading = True  # the next reading comes after it
                        self._start(0, self._look_closer, answer[1], answer[2])
            elif kind in ("_look_closer", "_measure_again"):
                self.reading = False
                if answer is not None:
                    self._merge(*answer)
            elif kind == "_translate_all":
                self.translating = [t for t in self.translating if answer is not None and t != answer]
                if answer is None or answer == self.ahead:
                    self.ahead = []
            else:
                self._translated(*answer)

    @property
    def subtitles(self) -> bool:
        """Whether to be as quick as possible. Online OCR engines never get that many screenshots."""
        return bool(self.small) and bool(getattr(self.ocr_processor.ocr_backend, "runs_locally", False))

    # ---- watching ----

    @timed
    def _follow(self, frame, calm, before):
        """Decide from the letters whether each text is still there. Hide the translation if it is covered, moved or
        gone. If other text may have taken its place, keep it until that has been read and translated."""
        now = frame.taken_at
        self._hide_the_old_page(frame, before)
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
        turned = bool(changed) and self._has_turned(changed, frame, before, now, states)
        if turned:
            self._remember_page()
            self.page += 1
            self.turned_at = now
        if changed:
            say("changed", len(changed), "of", len(self.blocks), "turned" if turned else "", collections.Counter(states.values()))
        moving = turned or bool(changed) and self._has_moved(changed, frame) or self._has_scrolled(changed + outgoing, frame, before, now)
        if turned:  # before anything is compared with the pages that were here earlier
            for b in changed:
                self._hide(b, now)
            self.blocks = [b for b in self.blocks if states[b.uid] != watch.GONE]
            self._show()
            if (self.ahead or self.translating) and self.effective_engine() == Offline.NAME:  # the next page needs the graphics card
                still_here = {b.original for b in self.blocks}
                if self.helpers:  # the translator may be busy starting something, and looking at the screen can't wait for that
                    self.helpers.submit(offline_translator.drop, still_here, time.perf_counter())
                else:
                    offline_translator.drop(still_here, time.perf_counter())
                if not still_here.intersection(self.ahead):
                    self.ahead = []
            self._new_light(frame)
        recalled = self._recall(frame, now, {b.uid for b in self.blocks if b.outgoing or b.doubt_since or states[b.uid] == watch.GONE})
        waited_for = {uid for b in self.blocks if not b.failed for uid in b.replaces}
        staying = []
        for b in sorted(self.blocks, key=lambda b: b.looked_at) if len(self.blocks) > 8 else self.blocks:
            state = states[b.uid]
            if b.outgoing:
                stays = not moving and (now - b.outgoing < HOLD if b.uid in waited_for else
                                        now - b.outgoing < (TITLE_HOLD if self._is_short_title(b, len(self.blocks)) else UNSURE_HOLD) and
                                        self._may_be_text(b, frame, now))
                state = watch.KEPT
            elif state in (watch.SAME, watch.KEPT):
                b.doubt_since, b.misses, b.other, stays = 0.0, 0, "", True
            else:
                stays = not turned and state == watch.PARTLY or not moving and self._may_be_text(b, frame, now) and \
                    not (b.doubt_since and now - b.doubt_since > TITLE_HOLD and state == watch.GONE and self._is_short_title(b, len(self.blocks)) and
                         len(self.blocks) <= ALONE)  # in a menu, a label may only sway
                b.doubt_since = b.doubt_since or now
                state = watch.KEPT
            if not stays:
                self._hide(b, now)
                continue
            if state == watch.KEPT and not b.doubt_since:
                b.busy_since = [t for t in b.busy_since if now - t < 1.5] + [now]
            if (state == watch.SAME or turned and not b.doubt_since) and max(map(abs, b.watched.sway)) > watch.STEP:
                # It moved a little and stands still there, so its translation goes there too
                if not b.swayed_at:
                    b.swayed_at = now
                    b.floats = b.floats or bool(b.busy_since) and b.busy_since[-1] - b.busy_since[0] > 0.8
                # On a new page it isn't the same label that moved, but another one that says the same
                on_new_page = now - self.turned_at < STAYS_THERE and not b.floats
                if on_new_page or now - b.swayed_at > (FLOATS_THERE if b.floats else STAYS_THERE):
                    b = self._placed_at(b, frame, *b.watched.sway)
                    self.in_place_since = now
                    self.dirty |= bool(b.translated)
            else:
                b.swayed_at = 0.0
            staying.append((b, state))
        self.blocks = [b for b, _ in staying] + recalled
        self._show()  # hide what is gone first: everything after this takes longer
        self.began_at = 0.0
        self.covers_until = time.perf_counter() + COVER_TIME_PER_LOOK
        now_known = {b.uid: state for b, state in staying}
        self.blocks = [self._update_look(b, frame, now_known[b.uid], now, calm) if b.uid in now_known else b for b in self.blocks]
        if self.measuring:
            here = {b.uid for b in self.blocks}
            self.measuring = {uid: job for uid, job in self.measuring.items() if uid in here}
        self._show()
        if self.hidden:
            self._bring_back(frame, calm, now, before or frame)

    def _hide_the_old_page(self, frame, before):
        """To compare a page of long texts exactly takes a while. What is clearly gone goes first."""
        if before is None or len(self.on_screen) < TOGETHER or self.left_at or self._in_box():
            return
        gone = {b.uid for b in self.on_screen if self._is_clearly_gone(b, frame)}
        if len(gone) >= TOGETHER:
            self.on_screen = [b for b in self.on_screen if b.uid not in gone]
            self.signals.result.emit(self.area, self.on_screen)
            self.dirty = True  # after the exact comparison, what is still there after all is shown again
            say("the old page is gone", len(gone))

    @staticmethod
    def _is_clearly_gone(b, frame):
        return b.watched is not None and not b.doubt_since and not b.outgoing and len(b.busy_since) < 3 and not b.floats and \
            b.watched.is_clearly_gone(frame.pixels)

    def _new_light(self, frame):
        """On the next page of a menu, another button is highlighted. Its label stays, but not in the old shade."""
        for i, b in enumerate(self.blocks):
            new = b.look and not b.outgoing and looks.in_this_light(frame.pixels, b.look)
            if new and new is not b.look:
                self.blocks[i] = replace(b, look=new)
                self.dirty |= b.shown
        self._show()

    @staticmethod
    def _key_of(b):
        return b.original, tuple(round(v / 4) for v in b.watched.rect)

    def _remember_page(self):
        """What was on the page that goes now, if all of it was translated."""
        page = [b for b in self.blocks if not b.outgoing and b.watched is not None]
        if len(page) >= TOGETHER and all(b.released or b.failed for b in page):
            texts = frozenset(self._key_of(b) for b in page if b.released)
            self.known_pages[texts] = True
            self.known_pages.move_to_end(texts)
            while len(self.known_pages) > KNOWN_PAGES:
                self.known_pages.popitem(last=False)

    def _release(self) -> bool:
        """The translations of a new page come up in one step, not one after the other. A line of a dialogue or a label that
        changed never waits. Returns whether there is something new to show."""
        ready = [b for b in self.blocks if b.translated and not b.waits and not b.released]
        if not ready:
            return False
        page = [b for b in self.blocks if not (b.released or b.failed or b.outgoing)]
        now = time.perf_counter()
        together = len(page) >= TOGETHER and not self.subtitles and self.pools is not None
        if together:
            since = max(self.turned_at, min(b.first_seen for b in page))
            complete = all(b.translated for b in page) and self.merged_at >= self.turned_at
            if not complete and now - max(since + TOGETHER_FOR - STRAGGLERS, self.released_at) < STRAGGLERS and not self._is_known_page():
                return False
        self._look_afresh(ready, now)
        say("released", len(ready), "of", len(page), "new", "together" if together else "", round(now - self.turned_at, 2), "after the page turned")
        for b in ready:
            b.released = True
        self.released_at = now
        return True

    @timed
    def _look_afresh(self, blocks, now):
        """A menu may have been read while it was still fading in, half transparent. Before its translations come up, their colors
        are measured again if the picture there has changed since."""
        frame = self.frame
        if not blends_in() or self.subtitles or frame is None:
            return

        def has_changed(b):
            if not b.look or not b.nearby or b.paragraph is None or b.doubt_since or b.outgoing or self._is_busy(b, now):
                return False
            rect, before = b.nearby
            here = watch.cut(frame.pixels, rect)
            return here.shape == before.shape and float(np.median(np.abs(here[::3, ::3, :3].astype(np.int16) - before[::3, ::3, :3]).max(axis=2))) > FADED
        faint = [b for b in blocks if has_changed(b)]
        if not faint:
            return
        frame.rgb  # made once, before they all want it
        fresh = list((self.helpers.map if self.helpers and len(faint) > 1 else map)(
            lambda b: looks.read_look(frame.rgb, b.lines, b.size, b.vertical), faint))
        kept = [b.look for b in self.blocks if b.look and not any(b is f for f in faint)]
        styled = iter(looks.match_styles([look for look in fresh if look], kept))
        for b, look in zip(faint, fresh):
            if not look:
                continue
            watched = watch.Watched(frame.pixels, b.lines, b.size, b.vertical, look.letters, look.letters_at, look.color)
            new = replace(next(styled), align=b.look.align, letters=None)
            if watched.ok:
                say("measured again", len(b.original))
                b.look, b.watched, b.nearby, b.look_read_at = new, watched, self._surroundings(frame, watched.rect, b.size), frame.taken_at

    def _is_known_page(self) -> bool:
        """Whether everything that was on a page that was here before is here again."""
        if not self.known_pages:
            return False
        here = {self._key_of(b) for b in self.blocks if b.translated and not b.outgoing and b.watched is not None}
        fresh = {self._key_of(b) for b in self.blocks if b.translated and not b.released and b.watched is not None}
        return any(texts <= here and not fresh.isdisjoint(texts) for texts in self.known_pages)

    @timed
    def _remember(self, blocks):
        """Menus are opened again and again, so what they looked like is kept, together with their translations."""
        for b in blocks:
            if b.settled and b.nearby and b.watched is not None and not b.translated.startswith("⚠") and \
                    _covered_by([b.watched.rect], [b.nearby[0]]) > 0.999:  # not while its window slides in and cuts it off
                key = self._key_of(b)
                # Its own copy: the text itself may move along with a window, and what is remembered must not
                old, new = self.remembered.get(key), b.watched
                same = old and old.watched.first is new.first and old.watched.letters is new.letters and old.watched.rect == new.rect
                if same:
                    old.watched.strokes_before = None, 0  # it may still hold an older picture
                self.remembered[key] = r = replace(
                    b, watched=old.watched if same else new.packed(), around=None, returning=(), paragraph=None)
                self.remembered.move_to_end(key)
                pictures = r.nearby[1], r.watched.first, r.watched.cells, r.watched.letters, r.look and r.look.patch, r.look and r.look.letters
                self.remembered_bytes[key] = sum(p.nbytes for p in pictures if p is not None)
        most = REMEMBERED_SIZE * self.frame.pixels.nbytes if self.frame else 0
        while len(self.remembered) > REMEMBERED_TEXTS or self.remembered and sum(self.remembered_bytes.values()) > most:
            key = self.remembered.popitem(last=False)[0]
            del self.remembered_bytes[key]
            self.tried.pop(key, None)

    @timed
    def _recall(self, frame, now, going) -> list:
        """A text that was translated before is there again, in the same place and exactly as it was: then its translation
        is too, without reading anything. `going`: the uids of texts that are not certain any more."""
        if not self.remembered or self.wants_reset or not going and now - self.appeared_at > RECALL_FOR:
            return []
        until = time.perf_counter() + RECALL_TIME
        # What was hidden a moment ago is up to _bring_back, which knows about windows that are fading out
        here = [r for b in self.blocks if b.uid not in going for r in b.lines] + \
            [r for b in self.hidden if b.translated and now - b.hidden_since < REMEMBER and b.on_top_changed for r in b.lines]
        keys = list(self.remembered)[::-1]  # the latest ones first
        start = self.recall_from % len(keys)
        found, alike = [], []
        for n, key in enumerate(keys[start:] + keys[:start]):
            if time.perf_counter() > until:
                self.recall_from = start + n  # the others at the next look
                break
            b = self.remembered[key]
            rect, before = b.nearby
            if _covered_by(b.lines, here) > 0.1:
                continue
            if self._nothing_new(rect, self.tried.get(key), now):
                continue
            exactly = b.watched.is_exactly(frame.pixels, before, rect)
            if not exactly and not (b.busy_since and b.watched.is_back(frame.pixels, before, rect)):
                self.tried[key] = now
                continue
            if not found and not alike:
                until += RECALL_MENU_TIME
            here += b.lines
            b = replace(b, uid=next(_numbers_of_blocks), outgoing=0.0, doubt_since=0.0, misses=0, other="", replaces=(), waits=False, early="",
                        hides=0, busy_since=[], floats=b.floats or bool(b.busy_since), swayed_at=0.0, first_seen=now, read_at=now, readings=0, shown_at=time.perf_counter(),
                        failed=False, settled=True, confirmed=True, spot=replace(b.spot), on_top=(), on_top_changed=0.0, window_came=0.0,
                        hidden_since=0.0, returning=(), around=None, clip=(), nearby=self._surroundings(frame, b.watched.rect, b.size),
                        released=False, outdated=True)  # the letters are the same, and _update_look corrects what is behind them
            b.guessed = not exactly
            b.watched = b.watched.unpacked()  # its own copy
            b.watched.move(frame.pixels, 0, 0)
            if b.look:
                b.look = looks.in_this_light(frame.pixels, b.look)
            (found if exactly else alike).append(b)
        else:
            self.recall_from = 0
        if len(alike) >= RECALL_TOGETHER:
            found += alike
        if found:
            say("recalled", len(found), [(b.original[:14], b.translated[:14], b not in alike) for b in found])
            there = [r for b in found for r in b.lines]
            taken = {b.uid for b in self.blocks if b.uid in going and
                     (_covered_by(b.lines, there) > 0.3 or any(_covered_by(f.lines, b.lines) > 0.6 for f in found))}  # or a shorter one came
            self.blocks = [b for b in self.blocks if b.uid not in taken]
            self.hidden = [b for b in self.hidden if _covered_by(b.lines, there) < 0.5]
            self.dirty = True
        return found

    def _windows_over(self, b, windows, area=None):
        """The windows that the text is in or behind, and the title of the last one: a browser puts its tab there."""
        area = area or self.area
        x, y = area["left"], area["top"]
        x0, y0, x1, y1 = watch.shifted(looks.union(b.lines), x, y)
        # The OCR's boxes are a little larger than the letters. A window that only touches the space covers nothing
        edge = round(0.08 * b.size)
        x0, y0, x1, y1 = x0 + edge, y0 + edge, x1 - edge, y1 - edge
        found = []
        for w in windows:
            left, top, right, bottom = w.rect
            if left < x1 and right > x0 and top < y1 and bottom > y0:
                found.append((w.id, watch.shifted(w.rect, -x, -y)))  # in the area, which may be a window that moves
                if w.id == self.window or left <= x0 and top <= y0 and right >= x1 and bottom >= y1:
                    return tuple(found), self._title(w)
        return tuple(found), ""

    def _cut_out(self, changed, b, area, frame) -> tuple:
        """Which parts of `area` a translation must leave free: the windows that came up there, and the rest. A window is
        cut out exactly, without its shadow. `changed` are the places where something looks different."""
        if not changed:
            return (), ()
        left, top = self.area["left"], self.area["top"]
        x0, y0, x1, y1 = looks.union(b.lines)
        clip = []
        for w in frame.windows:
            a, c, d, e = watch.shifted(w.rect, -left, -top)
            if w.id == self.window or a <= x0 and c <= y0 and d >= x1 and e >= y1:
                break  # the window that the text is in
            inside = [(max(a, r[0]), max(c, r[1]), min(d, r[2]), min(e, r[3])) for r in changed]
            inside = [r for r in inside if r[0] < r[2] and r[1] < r[3]]
            if inside and _covered_by([looks.union(inside)], inside) > 0.6:
                clip.append(self._final_edge(looks.union(inside), (a, c, d, e), area, b))
                shadow = round(2 * b.size)
                changed = watch.outside(changed, [(a - shadow, c - shadow, d + shadow, e + shadow)])
        return tuple(clip), tuple(changed)

    @staticmethod
    def _final_edge(seen, window, area, b) -> tuple:
        """A window grows a little while it opens, but Windows says at once where it will end. Cutting there right away
        means that the translation is cut only once. `seen` is the part of `area` where it can be seen already."""
        final = max(window[0], area[0]), max(window[1], area[1]), min(window[2], area[2]), min(window[3], area[3])
        grows = [8 + GROWS_BY * (window[2 + i % 2] - window[i % 2]) for i in range(4)]  # 8: how exactly `seen` is known
        near = [abs(s - f) <= g for s, f, g in zip(seen, final, grows)]
        # Its edge goes all the way across: what is behind it is the window, even if that still has the page's color
        edges = [near[i] and near[1 - i % 2] and near[3 - i % 2] and final[i] == window[i] for i in range(4)]
        if not all(near) and not any(edges):
            return seen  # a large window that is mostly see-through, for example. Only what can be seen of it counts
        # Letters that can still be read stay covered, or the original would show next to the window
        return final if not _covered_by([final], b.lines) or _covered_by([seen], b.lines) else seen

    def _title(self, w):
        """Without numbers, and "" for a program that keeps changing its title, for example to show its speed."""
        title, times = re.sub(r"\d+", "", w.title), self.titles.get(w.id, ("", ()))[1]
        return "" if len(times) > 6 else title

    @timed
    def _note_windows(self, frame):
        now, titles = frame.taken_at, {}
        area = frame.area or self.area
        there = {w.id: watch.shifted(w.rect, -area["left"], -area["top"]) for w in frame.windows} if area else {}
        self.closed_windows = [c for c in self.closed_windows if now - c[0] < 3] + \
            [(now, rect) for window, rect in self.open_windows.items() if window not in there]
        for window, rect in there.items():
            if self.open_windows.get(window, rect) != rect:
                self.moved_windows[window] = now
        self.moved_windows = {window: t for window, t in self.moved_windows.items() if window in there}
        self.open_windows = there
        for w in frame.windows:
            title = re.sub(r"\d+", "", w.title)
            before, times = self.titles.get(w.id, (title, ()))
            times = tuple(t for t in times if now - t < 10)
            titles[w.id] = title, times if title == before else times + (now,)
        self.titles = titles
        # A window that was closed takes its texts with it. They must not move over to the window that was behind it
        gone = {b.uid for b in self.blocks if there and b.host and b.host not in there and b.host != self.window}
        if gone:
            self.dirty |= any(b.shown for b in self.blocks if b.uid in gone)
            self.closed_texts = [c for c in self.closed_texts if now - c[0] < 3] + \
                [(now, _only_letters(b.original)) for b in self.blocks if b.uid in gone]
            self.blocks = [b for b in self.blocks if b.uid not in gone]
        for b in self.blocks:
            on_top = self._windows_over(b, frame.windows)
            if on_top != b.on_top:
                if b.on_top and (on_top[0] != b.on_top[0] or on_top[1] and b.on_top[1]):
                    b.on_top_changed = now
                    self.alert_until = time.perf_counter() + ALERT_FOR  # it may not be drawn yet
                    if on_top[0] != b.on_top[0]:
                        b.window_came = now
                    if b.on_top[0] and on_top[0] and b.on_top[0][-1] != on_top[0][-1]:
                        self.dirty |= b.shown  # the overlay belongs to that window, see TranslateController._show_in_place
                b.on_top = on_top

    def _is_covered(self, b, state, now):
        """The letters are not what they were. Did another window or tab come up there? Then what is there now has
        nothing to do with the old translation, even if it is text too."""
        if state != watch.GONE and not b.outgoing and self._is_cut_off(b, self.frame):
            return True
        if state in (watch.KEPT, watch.PARTLY) and not b.outgoing:
            # A new window fades in, so the first sign of it is enough. Over a video there are always such signs
            return b.window_came > now - ALERT_FOR and not self._is_busy(b, now)
        if state != watch.GONE and not b.outgoing:
            return False
        since = b.outgoing or b.doubt_since or now
        return bool(b.on_top_changed) and b.on_top_changed > since - COVER_TIME

    def _is_cut_off(self, b, frame, shift=(0, 0)):
        """Whether another window covers a part of the letters, even if it is only their lower ends."""
        lines = looks.union([watch.shifted(r, *shift) for r in b.lines])
        windows = self._windows_over(replace(b, lines=[lines]), frame.windows)[0] if b.hidden_since else b.on_top[0] if b.on_top else ()
        # It takes a moment until a window is drawn where Windows says it is. Meanwhile a hidden text stays hidden
        recent = {id for id, t in self.moved_windows.items() if b.hidden_since and t > frame.taken_at - ALERT_FOR}
        return any(id != self.window and not (r[0] <= lines[0] and r[1] <= lines[1] and r[2] >= lines[2] and r[3] >= lines[3]) and
                   b.watched.is_cut_by(frame.pixels, r, *shift, id in recent) for id, r in windows)

    @timed
    def _has_scrolled(self, changed, frame, before, now):
        """Whether the page moved so far that the old text is no longer on it."""
        for b in changed[:3] if before is not None else ():
            shift = None if self._is_busy(b, now) else b.watched.scrolled(frame.pixels, before.pixels)
            if shift and not self._rolled_up(b, shift):
                return True
        return False

    @timed
    def _has_turned(self, changed, frame, before, now, states=None):
        """Whether this is another page: several texts are gone at once, or one or two together with much of what was around
        them. Then nothing of the old page may stay. Otherwise it is the next line of a dialogue or of subtitles, or a label
        that changed, and the old translation waits for the new one."""
        known = [b for b in self.blocks if not b.outgoing]
        going = [b for b in self.blocks if (b.outgoing or b.doubt_since) and now - (b.doubt_since or b.outgoing) < PAGE_TURNS_IN or b in changed]
        fresh = [b for b in changed if not b.doubt_since]
        if len(going) >= TOGETHER and fresh:
            # A few labels of a large menu that sway or glow are easily lost for a moment. That is no other page
            calm = [b for b in going if not (b.floats or b.swayed_at or self._is_busy(b, now))]
            others = [b for b in self.blocks if b not in going]
            all_sway = states is not None and sum(states.get(b.uid) == watch.KEPT for b in others) > 0.5 * len(others)
            return len(calm) >= TOGETHER and not all_sway or len(going) >= 0.3 * len(self.blocks)
        # Often the letters go first, and the rest of the picture changes a moment later
        fresh = [b for b in changed if not b.doubt_since or now - b.doubt_since < PAGE_TURNS_IN]
        if not fresh or len(fresh) < 0.6 * len(known) or self.subtitles or any(self._is_busy(b, now) for b in fresh):
            return False
        beside = np.ones(frame.dots.shape[:2], bool)
        for b in known:
            x0, y0, x1, y1 = (max(v, 0) // 5 for v in b.watched.rect)
            beside[y0:y1 + 1, x0:x1 + 1] = False
        if self.restless is not None and self.restless.shape == beside.shape:
            beside &= self.restless < 0.15  # a film or a game that moves all the time says nothing about the page
        return beside.mean() > 0.2 and float(frame.changes(before)[beside].mean()) > max(NEW_PAGE_CHANGE, 3 * self.usual_share)

    def _is_another_page(self, found, now):
        """A single text is gone, and several others were read, most of them where there was none. In front of a game that moves, the
        pixels alone don't tell this from the next line of a dialogue. The old translation has nothing to do with this page."""
        return not self.subtitles and 0 < len(self.blocks) < TOGETHER and \
            all(0 < (b.outgoing or b.doubt_since) <= now for b in self.blocks) and \
            sum(not any(_covered_by(f.lines, b.lines) > 0.1 for b in self.blocks) for f in found) >= TOGETHER

    def _may_be_text(self, b, frame, now):
        """If this says no, the text is certainly gone. Otherwise the OCR has to find out what is there now."""
        # Whether a video plays behind a new text isn't known from the text itself yet, but the whole screen tells
        moves = self._is_busy(b, now) or now - b.first_seen < 3 and self.restless is not None and (self.restless > 0.15).mean() > 0.3
        return b.watched.text_here(frame.pixels) or moves and \
            (b.watched.strokes_here(frame.pixels) or not b.watched.can_tell(frame.pixels))

    def _hide(self, b, now):
        b.hides = b.hides + 1 if now - b.last_hidden < 5 else 1
        if b.original in self.styles:
            self.styles[b.original].update()
        b.hidden_since = b.last_hidden = now
        b.searches, b.returning, b.tried = 0, (), 0.0
        self.fruitless = 0  # something else may be there now
        b.doubt_since, b.misses, b.unread, b.other, b.around, b.clip = 0.0, 0, 0, "", None, ()
        if not b.outgoing:
            self.hidden.append(b)
        self.dirty |= bool(b.translated)

    def _rolled_up(self, b, shift):
        """Live captions move up by a line when the next one starts. That isn't scrolling: the text goes on."""
        return self.subtitles and abs(shift[0]) <= watch.STEP and -2.2 * b.size <= shift[1] < 0

    @timed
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

    def _is_filling(self):
        """Whether a whole menu is still waiting for translations. That comes before how smoothly covers move."""
        return len(self.blocks) > 8 and any(not b.translated and not b.failed for b in self.blocks)

    @timed
    def _update_look(self, b, frame, state, now, calm):
        """Keep the cover right when the background changes. The translation itself stays exactly as it is."""
        busy = self._is_busy(b, now)
        b.outdated |= state == watch.KEPT or busy  # a film changes slowly in places, and even that shows at a cover's edge
        b = self._take_look(b)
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
            if b.caption and watch.are_strokes(b.around[1], pixels, clip, area):
                clip = ()  # the next words of a live caption, which the cover hides until they are translated too
            windows, clip = self._cut_out(clip, b, area, frame)
            if _covered_by(b.lines, clip) > 0.5:  # its own background changed: a highlight, not something on top
                b.around, clip = (area, pixels.copy()), ()
            # The letters are all still there, so nothing lies on them: at most a window's shadow. Without this
            # the original text would show through the translation there
            edge = max(2, round(0.15 * b.size))
            clip = watch.outside(clip, [(r[0] - edge, r[1] - edge, r[2] + edge, r[3] + edge) for r in b.lines])
            clip = windows + tuple(clip)
            if clip != b.clip:
                b, self.dirty = replace(b, clip=clip), True
            if windows:
                return b  # a window rests against the text. Its colors aren't the background of the text
        if (b.doubt_since or b.outgoing) and not busy:
            return b  # what is here now may be a window or other text, so its colors say nothing
        if not calm and not busy and state != watch.SAME and self.turned_at != now:
            # Wait until things stand still here: the text itself may be gone at the next look. Elsewhere a video may
            # go on for hours, and a cover that was read through a window that fades out must not stay that long
            return b
        other = bool(b.doubt_since or b.outgoing)  # its text is gone, but its translation stays until the new one is ready
        # Such as a bar with a hint while the game behind it goes dark, or a label that stays while another button is highlighted
        if b.look and not other and (busy and b.look.patch is None or now - self.turned_at < 0.5):
            new = looks.in_this_light(frame.pixels, b.look)
            if new is not b.look:
                self.dirty |= b.shown
                b = replace(b, look=new)
        if busy and b.look and b.look.patch is not None and (b.outdated or other) and \
                (other or not b.watched.recolored or now - b.look_read_at < 0.5):  # letters in another color: read everything now and then
            if now - b.looked_at < COVER_EVERY * (3 if self._is_filling() else 1) or time.perf_counter() > self.covers_until:
                return b
            x, y, *_ = watch.shifted(b.watched.rect, *b.watched.sway)
            new = looks.follow_background(frame.rgb, b.look, None if other else b.watched.letters, (x, y))
            if new is not None:
                b.outdated, b.looked_at = False, now
                if new is b.look:
                    return b
                self.dirty |= b.shown
                return replace(b, look=new)
        if b.look is None or not b.outdated or now - b.look_read_at < (0.5 if busy or b.doubt_since else 0):
            return b
        if b.uid in self.measuring:
            return b
        b.outdated = False
        dx, dy = b.watched.sway
        lines = [looks.union((r, watch.shifted(r, dx, dy))) for r in b.lines] if dx or dy else b.lines
        b.looked_at = b.look_read_at = now
        self._measure(b, frame, lines)
        return self._take_look(b)

    def _measure(self, b, frame, lines):
        """Find out its colors. That takes 5 to 50 ms, and a page may turn at any moment, so it happens in the background. Only for a
        line of a dialogue or subtitles it is done at once, or its cover would follow late while a box fades in."""
        rgb, size, vertical, old = frame.rgb, b.size, b.vertical, b.look
        if self.helpers and (len(self.blocks) > ALONE or len(lines) > 2):
            self.measuring[b.uid] = self.helpers.submit(looks.read_look, rgb, lines, size, vertical, old), old
        else:
            done = Future()
            done.set_result(looks.read_look(rgb, lines, size, vertical, old))
            self.measuring[b.uid] = done, old

    def _take_look(self, b):
        """Its new colors, if they are known by now."""
        job, old = self.measuring.get(b.uid, (None, None))
        if job is None or not job.done():
            return b
        del self.measuring[b.uid]
        if job.exception():
            logger.error("The colors of a text could not be found out", exc_info=job.exception())
            return b
        new = job.result()
        if b.look is not old:  # it got another one meanwhile
            b.outdated = True
        if new is None or b.look is not old:
            return b
        new = looks.with_background(b.look, new, b.watched.recolored)
        if new is b.look:
            return b
        self.dirty |= b.shown
        return replace(b, look=new)

    @timed
    def _bring_back(self, frame, calm, now, before):
        """Text only counts as found once it stands still: it must be in the same place in two screenshots."""
        def is_at(b, shift):
            if b.hidden_since <= self.turned_at:
                # Another page came up since then. Its label may only end with the same characters: 分辨率 and 渲染分辨率
                if shift != (0, 0) or not b.watched.is_exactly(frame.pixels, b.nearby[1], b.nearby[0]):
                    return False
            return b.watched.is_at(frame.pixels, *shift) and b.watched.is_at(before.pixels, *shift) and \
                not self._is_cut_off(b, frame, shift) and not self._is_cut_off(b, frame)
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
            if not self._nothing_new(b.watched.rect, b.tried, now):
                shift, b.tried = (0, 0) if is_at(b, (0, 0)) else None, before.taken_at
            else:
                shift = None
            if shift is None and try_moved and now - b.hidden_since < 4:
                shift = next((s for s, _ in self.shifts if is_at(b, s)), None)
                if shift is None and b.searches < 4 and b.hidden_since > self.turned_at and \
                        time.perf_counter() - started < SEARCH_TIME:  # on another page, only the same place counts
                    searches += 1
                    b.searches += 1
                    shift = b.watched.find(frame.gray) or (searches <= 3 and b.watched.find(frame.gray, frame.half))
                    if not shift or not is_at(b, shift):
                        shift = None
                    else:
                        if all(max(abs(shift[0] - s[0]), abs(shift[1] - s[1])) > watch.STEP for s, _ in self.shifts):
                            self.in_place_since = before.taken_at  # it was there by then, and so is all that moved with it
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

    @staticmethod
    def _is_short_title(b, texts) -> bool:
        """A large word in front of the picture, like "Ready!" or "Start!". The next one says something else. Subtitles and dialogue
        are further down, and there only a very short word counts: the next line may well take a moment. Nor does a label of a menu:
        `texts` is how many there are on the screen."""
        letters, above = len(_only_letters(b.original)), b.y + b.h / 2 < ABOVE_SUBTITLES
        return b.size >= looks.LARGE and len(b.lines) == 1 and letters <= (WORD if above and texts <= ALONE else 3) and bool(b.look and b.look.patch is not None)

    @staticmethod
    def _lines_now(b):
        """Where its letters are at this moment: a label may float a few pixels up and down."""
        dx, dy = b.watched.sway
        return [watch.shifted(r, dx, dy) for r in b.lines] if dx or dy else b.lines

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

    @timed
    def _read_if_needed(self, frame, calm):
        now = frame.taken_at
        if self.reading:
            return
        if self.subtitles:
            if not self._subtitle_due(frame, now):
                return
            self._start_reading(frame)
            return
        doubts = [now - b.doubt_since for b in self.blocks if b.doubt_since and not b.outgoing]
        if doubts and min(doubts) < 1.5:  # other text took the place of a translation: find out what it says
            # At once if the last reading was still of what was there before
            older = self.read_frame is not None and self.read_frame.taken_at < now - min(doubts) and \
                getattr(self.ocr_processor.ocr_backend, "runs_locally", False)
            if now - self.last_read_end < READ_AGAIN and self.pools and not older:
                return
        else:
            changed = frame.changes(self.read_frame)
            local, at_once = getattr(self.ocr_processor.ocr_backend, "runs_locally", False), False  # online: never more often
            counted = local and (self.reads_again or self._may_have_counted(frame, now))
            if self.read_frame is not None and np.count_nonzero(changed) < 4 and \
                    not self._unsettled(now) and not doubts and not counted and not self.reads_again:
                self.changed_since = 0.0
                return
            self.changed_since = self.changed_since or now
            interval = max(config.translate_interval_seconds, 0.2) if self.pools else 0
            if local and self.turned_at > self.read_of > 0:
                at_once = True  # what was read last is of the page before
            elif counted or local and any(self._is_complete(b, now) for b in self.blocks):
                at_once = True  # the second reading, which makes it certain
            elif local and any(not b.settled and not b.translated and not b.outgoing and not self._is_busy(b, now) and self._changed_nearby(b)
                               for b in self.blocks):
                at_once = True  # it is being typed
            elif self._unsettled(now):
                interval = min(interval, SETTLE)
                # Reading itself took a part of the time already
                new = sum(not b.settled and now - b.first_seen < 3 for b in self.blocks)
                # A whole menu came up in one step, so nobody is typing it
                at_once = local and self.read_frame is not None and new and \
                    now - self.read_frame.taken_at >= (SETTLE if new < TOGETHER else SETTLE_MENU)
            elif local and self.read_frame is not None and self.appeared_at > self.read_frame.taken_at:
                # Something came up on a moving picture: don't wait for the usual time. Less eager in a film with many cuts
                at_once = now - self.last_read_end >= (
                    # A new page must not have to wait for a long reading that finds nothing new either
                    READ_AGAIN if self.fruitless < 5 or len(self.appearances) <= 3 else max(3 * READ_AGAIN, 2 * self.read_took))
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
        self._start_reading(frame)

    def _may_have_counted(self, frame, now) -> bool:
        """Whether a digit looks a little different since the last reading, as in a countdown."""
        return self.read_frame is not None and now - self.last_read_end >= READ_AGAIN and any(
            b.translated and not b.outgoing and re.search(r"\d", b.original) and
            b.watched.character_changed(frame.pixels) and not b.watched.character_changed(self.read_frame.pixels) for b in self.blocks)

    @timed
    def _start_reading(self, frame):
        self.changed_since, self.reads_again = 0.0, False
        self.read_frame, self.reading, self.read_of = frame, True, frame.taken_at
        frame.nudge, self.nudges = NUDGE if self.nudges else 0, False
        self._note_known(frame)
        self._start(0, self._read, frame, self.moves)

    def _note_known(self, frame):
        frame.in_doubt = [looks.union(b.lines) for b in self.blocks if b.doubt_since and not b.outgoing] + \
            [looks.union(b.lines) for b in self.hidden if b.hidden_since <= frame.taken_at]
        # When a whole menu came up, what was only read once is known too: if it reads exactly the same in the same place, its
        # colors and size needn't be measured again. Not for numbers, which may count, or a few texts, which may be being typed
        menu = not self.subtitles and sum(not b.settled for b in self.blocks) >= 8
        frame.known = [(b.original, b.lines) for b in self.blocks if (b.settled or menu and not re.search(r"\d", b.original))
                       and not b.doubt_since and not b.outgoing]
        frame.texts = {b.original for b in self.blocks + self.hidden}
        frame.shown = [(b.original, self._lines_now(b), bool(b.translated), b.settled) for b in self.blocks if not b.outgoing]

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
        if self.cut_at > self.read_frame.taken_at or self.appeared_at > self.read_frame.taken_at and len(self.appearances) <= 3:
            return True  # probably a new line, unless the video is one that always looks like this
        pause = SUBTITLE_EVERY * (2 if now - self.text_at > 15 else 1)
        return now - self.read_frame.taken_at >= pause or \
            any(not self._is_busy(b, now) and self._changed_nearby(b) for b in blocks)

    def _is_complete(self, b, now) -> bool:
        """Whether the letters themselves show that nothing is being added any more, whatever moves behind them."""
        if b.settled or b.translated or b.failed or b.doubt_since or b.outgoing or now - b.read_at < COMPLETE_AFTER or \
                b.readings > 2:
            return False
        rect, before = b.nearby
        return b.watched.is_complete(before, watch.cut(self.frame.pixels, rect), rect)

    def _unsettled(self, now):
        """Text on a moving background can only be confirmed by reading it a second time."""
        return any(not b.translated and not b.failed and not b.settled and now - b.read_at > (SETTLE_MENU if b.first_seen >= self.turned_at > 0 else SETTLE)
                   for b in self.blocks)

    def _picture(self, frame):
        img = Image.frombytes("RGB", frame.shot.size, frame.shot.bgra, "raw", "BGRX")
        for rect in self._in_front(frame):  # not a part of the chosen window, so nobody gets to read it
            img.paste((128, 128, 128), rect)
        return img

    def _read(self, frame, moves):
        img = self._picture(frame)
        if frame.nudge:
            img.paste(img.crop((frame.nudge, 0, *img.size)), (0, 0))
        with self.ocr_processor.ocr_lock:
            backend = self.ocr_processor.ocr_backend
            began = time.perf_counter()
            paragraphs = backend.scan(img) if backend else None
        if frame.nudge and paragraphs:
            def back(o):
                return replace(o, box=replace(o.box, center_x=o.box.center_x + frame.nudge / img.width))
            paragraphs = [replace(back(p), words=[back(w) for w in p.words or []]) for p in paragraphs]
        timings.note("Reading the screen", time.perf_counter() - began)
        say("read in", round(time.perf_counter() - began, 3), "picture was", round(began - frame.taken_at, 3), "old,", len(paragraphs or ()), "texts")
        if paragraphs is None:
            return None
        if self._has_left(paragraphs, frame):
            self.left_in_a_row += 1
            return LEFT
        self.left_in_a_row = 0
        paragraphs = [part for p in paragraphs for part in self._by_window(p, frame)]
        if modern_kanji.are_japanese([p.full_text for p in paragraphs], config.translate_source_lang):
            paragraphs = [replace(p, full_text=modern_kanji.modern(p.full_text)) for p in paragraphs]
        if not self.subtitles and getattr(backend, "runs_locally", False) and not frame.nudge:
            paragraphs = self._look_again(paragraphs, frame, img, backend)
            if len(paragraphs) >= MENU:
                frame.doubtful = img, backend, paragraphs
        if not self.subtitles:  # there, other lines follow each other in one place
            height, width = frame.pixels.shape[:2]
            paragraphs = self.readings.settle(paragraphs, frame.taken_at, changed=[
                (x0 / width, y0 / height, x1 / width, y1 / height) for x0, y0, x1, y1 in frame.in_doubt])
            frame.disputed = [(x0 * width, y0 * height, x1 * width, y1 * height) for x0, y0, x1, y1 in self.readings.disputed]
        self._look_up([self._key(_clean(p.full_text)) for p in paragraphs])
        self._ask_ahead(paragraphs, frame)
        if self.helpers and len(paragraphs) > 6:  # a menu: a few at the same time
            frame.rgb  # made once, before they all want it
            blocks = self.helpers.map(lambda p: self._block(p, frame), paragraphs)
            if not self.subtitles and getattr(backend, "runs_locally", False) and not frame.nudge and \
                    sum(_clean(p.full_text) not in frame.texts for p in paragraphs) >= MENU:
                twice = self._read_twice(paragraphs, frame, backend)
                say("read", len(twice), "of them twice after", round(time.perf_counter() - began, 3))
                blocks = list(blocks)
                for f in blocks:
                    if f and any(f.paragraph is p for p in twice):
                        f.settled = True
        else:
            blocks = (self._block(p, frame) for p in paragraphs)
        found = [f for f in blocks if f]
        say("colors known after", round(time.perf_counter() - began, 3))
        if not self.subtitles and getattr(backend, "runs_locally", False):
            found = [self._completed(f, frame, img, backend) for f in found]
        found = self._refresh_looks(found, frame)
        found.sort(key=lambda f: (round(f.y, 2), f.x))
        say("reading done after", round(time.perf_counter() - began, 3))
        return found, frame, moves

    def _completed(self, f, frame, img, backend):
        """The OCR sometimes leaves out the first or last character of a label: アドオ for アドオン. Its strokes were found right beside
        the others, so that part of the picture is read once more."""
        if not f.look or len(f.look.lines) != 1 or len(f.look.found) != 1 or self.not_completed[f.original] >= second_look.TRIES or \
                f.original in frame.texts:
            return f
        (a, _, c, _), (x0, _, x1, _) = f.look.found[0], f.look.lines[0]
        if max(a - x0, x1 - c) < 0.45 * f.size:
            return f
        short = _only_letters(f.original)
        for margin in second_look.MARGINS:
            for p in self._read_part(f.lines, margin, img, backend, [f.original]):
                text = _only_letters(_clean(p.full_text))
                if short and short in text and len(short) < len(text) <= len(short) + 2:
                    if whole := self._block(p, frame):
                        say("completed", f.original, "to", whole.original)
                        return whole
        self.not_completed[f.original] += 1
        return f

    def _has_left(self, paragraphs, frame) -> bool:
        """Whether another page came up while this one was being read. Then nobody needs its translations any more, and
        the next page would have to wait for them."""
        later = self.frame
        if self.subtitles or self.pools is None or self.left_in_a_row >= 2 or later is None or later is frame or \
                later.dots.shape != frame.dots.shape or self.restless is None:
            return False
        height, width = frame.dots.shape[:2]
        new = gone = 0
        for p in paragraphs:
            if _clean(p.full_text) in frame.texts:
                continue
            x0, x1 = (round((p.box.center_x + side * p.box.width / 2) * width) for side in (-1, 1))
            y0, y1 = (round((p.box.center_y + side * p.box.height / 2) * height) for side in (-1, 1))
            here = np.s_[max(y0, 0):y1 + 1, max(x0, 0):x1 + 1]
            if not self.restless[here].size or self.restless[here].mean() > 0.3:
                continue  # something moves behind it all the time, so this says nothing
            new += 1
            gone += np.count_nonzero(watch.difference(frame.dots[here], later.dots[here]) > SUDDEN) > 0.05 * self.restless[here].size and \
                not self._is_near(p.box, frame, later)
        return new >= TOGETHER and gone >= 0.7 * new

    @staticmethod
    def _is_near(box, frame, later) -> bool:
        """Whether the same letters are still there, perhaps a few pixels further: the labels of some menus sway."""
        height, width = frame.pixels.shape[:2]
        x0, x1 = (round((box.center_x + side * box.width / 2) * width) for side in (-1, 1))
        y0, y1 = (round((box.center_y + side * box.height / 2) * height) for side in (-1, 1))
        far = max(4, round(0.25 * min(x1 - x0, y1 - y0)))
        text = watch.cut(frame.pixels, (max(x0, far), max(y0, far), min(x1, width - far), min(y1, height - far)))
        if min(text.shape[:2]) < 8:
            return False
        around = watch.cut(later.pixels, (max(x0, far) - far, max(y0, far) - far, min(x1, width - far) + far, min(y1, height - far) + far))
        text, around = (cv2.cvtColor(np.ascontiguousarray(p[..., :3]), cv2.COLOR_BGR2GRAY) for p in (text, around))
        return float(text.std()) > 4 and float(cv2.matchTemplate(around, text, cv2.TM_CCOEFF_NORMED).max()) > 0.75

    def _read_twice(self, paragraphs, frame, backend) -> list:
        """A new page has to be read twice before it is shown. The second time can be while its colors and sizes are still being
        measured, in the newest screenshot. Returns the paragraphs that say the same in both, in the same place."""
        later = self.frame
        if later is None or later.taken_at - frame.taken_at < SETTLE_MENU or self.wants_reset or \
                (later.shot.size, later.area) != (frame.shot.size, frame.area):
            return []
        with self.ocr_processor.ocr_lock:
            found = backend.scan(self._picture(later)) or []
        if modern_kanji.are_japanese([p.full_text for p in found], config.translate_source_lang):
            found = [replace(p, full_text=modern_kanji.modern(p.full_text)) for p in found]

        def is_same(p, q):  # a label may float a little
            return _compact(_clean(p.full_text)) == _compact(_clean(q.full_text)) and \
                abs(p.box.center_x - q.box.center_x) < 0.3 * max(p.box.width, q.box.width) and \
                abs(p.box.center_y - q.box.center_y) < 0.5 * max(p.box.height, q.box.height)
        twice = [p for p in paragraphs if any(is_same(p, q) for q in found)]
        frame.agreed.update(_compact(_clean(p.full_text)) for p in twice)
        frame.read_twice = True
        return twice

    def _look_again(self, paragraphs, frame, img, backend):
        """Doubtful texts are read once more, in a small cut of the same picture: numbers that jumped, and in a menu the
        labels that were read in another way than the last time. That is much quicker than reading the whole screen again."""
        size = img.size
        places = [looks.text_lines(p, *size)[0] for p in paragraphs]
        page = [p.full_text for p in paragraphs]

        def read(lines, margin):
            return self._read_part(lines, margin, img, backend, page)
        left, until = second_look.LABELS_PER_READING, time.perf_counter() + second_look.TIME_FOR_NUMBERS
        before = {_compact(text) for text, _ in self.last_seen}  # a number that was read like this the last time too is right
        for old, lines, translated, settled in frame.shown:
            here = [i for i, place in enumerate(places) if place and paragraphs[i] and
                    max(_covered_by(place, lines), _covered_by(lines, place)) > 0.5]
            if translated:
                if len(here) == 1 and time.perf_counter() < until and second_look.is_a_jump(old, _clean(page[here[0]])) and \
                        _compact(_clean(page[here[0]])) not in before:
                    p = paragraphs[here[0]]
                    text = second_look.number_of(old, _clean(p.full_text), lambda margin: [_clean(q.full_text) for q in read(places[here[0]], margin)])
                    if text is None:
                        frame.unclear.append(lines)
                    else:
                        frame.agreed.add(_compact(text))
                        if text != _clean(p.full_text):
                            paragraphs[here[0]] = replace(p, full_text=text)
            elif not settled and len(paragraphs) >= MENU and left and len(lines) == 1 and \
                    not any(_only_letters(page[i]) == _only_letters(old) for i in here):
                left -= 1
                for margin in second_look.MARGINS:
                    found = read(lines, margin)
                    texts = [_only_letters(_clean(q.full_text)) for q in found]
                    if _only_letters(old) in texts:  # so it was read right the first time
                        for i in here:
                            paragraphs[i] = None
                        paragraphs.append(found[texts.index(_only_letters(old))])
                        places.append(())
                        break
                    if len(here) == 1 and any(t == _only_letters(_clean(page[here[0]])) and is_certain(q) for t, q in zip(texts, found)):
                        frame.agreed.add(_compact(_clean(page[here[0]])))
                        break
        return [p for p in paragraphs if p]

    def _read_part(self, lines, margin, img, backend, page):
        """What a small part of the picture says at these lines."""
        part, rect = second_look.cut_out(img, lines, margin)
        with self.ocr_processor.ocr_lock:
            found = backend.scan(part) or []
        found = [second_look.on_the_whole(p, rect, img.size) for p in found]
        if modern_kanji.are_japanese(page, config.translate_source_lang):
            found = [replace(p, full_text=modern_kanji.modern(p.full_text)) for p in found]

        def here(p):  # not what is next to it. It may be a longer one: at first only half a word was found
            there = looks.text_lines(p, *img.size)[0]
            return max(_covered_by(there, lines), _covered_by(lines, there)) > 0.5
        return [p for p in found if here(p)]

    def _look_closer(self, frame, moves):
        """The labels of a menu that the OCR wasn't certain of are read once more, each in a small cut of the same picture.
        That takes a tenth of a second instead of half of one, and the others are being translated already."""
        (img, backend, paragraphs), frame.doubtful = frame.doubtful, None
        page = [p.full_text for p in paragraphs]
        places = [looks.text_lines(p, *img.size)[0] for p in paragraphs]
        known = {_only_letters(old) for old, _, _, settled in frame.shown if settled}
        doubtful = [i for i, p in enumerate(paragraphs) if len(places[i]) == 1 and _compact(_clean(page[i])) not in frame.agreed and
                    _only_letters(_clean(page[i])) not in known and (frame.read_twice or second_look.is_doubtful(p, page))]
        self.looked_at = [(t, text) for t, text in self.looked_at if frame.taken_at - t < second_look.TRY_AGAIN_AFTER]
        doubtful = [i for i in doubtful if sum(text == page[i] for _, text in self.looked_at) < second_look.TRIES]  # a drawing
        until, found = time.perf_counter() + second_look.TIME_FOR_LABELS, []
        for i in sorted(doubtful, key=lambda i: len(page[i])):  # short ones are misread most often
            if time.perf_counter() > until:
                break  # they are read again with everything else
            self.looked_at.append((frame.taken_at, page[i]))
            p = second_look.better(paragraphs[i], lambda margin: self._read_part(places[i], margin, img, backend, page), page)
            if p:
                frame.agreed.add(_compact(_clean(p.full_text)))
                found.append(p)
        found = self.readings.settle(found, frame.taken_at, whole=False)
        frame.looked_closer = True
        return self._refresh_looks([f for f in (self._block(p, frame) for p in found) if f], frame), frame, moves

    def _ask_ahead(self, paragraphs, frame):
        """Next to a game, the translator needs most of the time. So it starts while the colors of new texts are still
        being worked out. Whether the texts were read right is found out later, before anything is shown."""
        read = [(_clean(p.full_text), p.box.center_x - p.box.width / 2, p.box.center_y - p.box.height / 2, p.box.width, p.box.height)
                for p in paragraphs]
        texts, asked = {r[0] for r in read}, [t for request in [self.ahead, *self.translating] for t in request]
        if len(asked) >= TOGETHER and sum(t in texts for t in asked) < 0.3 * len(asked) and self.effective_engine() == Offline.NAME:
            offline_translator.drop(texts, time.perf_counter())  # that page is gone, and this one should not have to wait for it
            self.ahead = []
        if self.subtitles or self.pools is None or self.ahead or self.effective_engine() not in (Offline.NAME, MicrosoftFree.NAME) or \
                self.banner or time.perf_counter() < self.blocked_until:
            return
        # What is being typed waits until it is complete, but on another page nothing goes on from the page before
        turned = self.merged_at < self.turned_at <= frame.taken_at
        before, shown = ([], ()) if turned else ([t for t, _ in self.last_seen], frame.texts)

        def is_new(text):
            return _has_source_text(text, config.translate_source_lang) and not self._known_translation(self._key(text)) and \
                not any(_same_text(text, t, ignore_numbers=True) for t in shown) and \
                not any(text.startswith(t) or t.startswith(text) for t in before)
        new = [r for r in read if is_new(r[0])]
        texts = list(dict.fromkeys(r[0] for r in new))[:OFFLINE_AT_ONCE]
        if texts:
            self._note_nearby(new, read)
            self._note_screen(texts)
            self.ahead_answers = {t: "" for t in texts}
            self.ahead = texts
            self._start(1, self._translate_all, texts, self.generation)

    def _block(self, p, frame):
        text = _clean(p.full_text)
        if not _has_source_text(text, config.translate_source_lang):
            return None
        height, width = frame.pixels.shape[:2]
        lines, size, vertical = looks.text_lines(p, width, height)
        b = p.box
        if any(text == known and min(_covered_by(lines, there), _covered_by(there, lines)) > 0.7 for known, there in frame.known):
            return TranslatedBlock(text, "", b.center_x - b.width / 2, b.center_y - b.height / 2, b.width, b.height,
                                   lines=lines, size=size, vertical=vertical, read_at=frame.taken_at, paragraph=p)
        look = looks.read_look(frame.rgb, lines, size, vertical)
        if look is None:
            return None
        watched = watch.Watched(frame.pixels, lines, size, vertical, look.letters, look.letters_at, look.color)
        if not watched.ok:
            return None
        look.letters = None  # no longer needed
        block = TranslatedBlock(
            text, "", b.center_x - b.width / 2, b.center_y - b.height / 2, b.width, b.height,
            look if blends_in() else None, lines, size, vertical, watched, frame.taken_at, looked_at=frame.taken_at, look_read_at=frame.taken_at,
            nearby=self._surroundings(frame, watched.rect, size), paragraph=p, first_seen=frame.taken_at,
            caption=self.subtitles)
        block.on_top = self._windows_over(block, frame.windows, frame.area)
        return block

    def _without(self, f, known, frame):
        """The OCR sometimes joins texts that it kept apart before. Returns the part that isn't known yet, or None."""
        height, width = frame.pixels.shape[:2]

        def is_known(word):
            x, y = word.box.center_x * width, word.box.center_y * height
            return any(r[0] - 2 <= x <= r[2] + 2 and r[1] - 2 <= y <= r[3] + 2 for b in known for r in b.lines)
        words = [w for w in f.paragraph.words or [] if not is_known(w)]
        return self._paragraph(words, f.paragraph) if words else None

    @staticmethod
    def _paragraph(words, whole):
        """A paragraph of only some of the words of another one."""
        edges = [(w.box.center_x - w.box.width / 2, w.box.center_y - w.box.height / 2,
                  w.box.center_x + w.box.width / 2, w.box.center_y + w.box.height / 2) for w in words]
        x0, y0, x1, y1 = looks.union(edges)
        return Paragraph("".join(w.text + (w.separator or "") for w in words).strip(), words,
                         BoundingBox((x0 + x1) / 2, (y0 + y1) / 2, x1 - x0, y1 - y0), whole.is_vertical)

    def _by_window(self, p, frame):
        """The OCR may join the text in a window with the text of the page behind it. They never belong together."""
        height, width = frame.pixels.shape[:2]
        parts, area = {}, frame.area or self.area
        for w in p.words or [] if area else ():
            x, y = area["left"] + w.box.center_x * width, area["top"] + w.box.center_y * height
            window = next((o.id for o in frame.windows if o.rect[0] <= x < o.rect[2] and o.rect[1] <= y < o.rect[3]), None)
            parts.setdefault(window, []).append(w)
        if self.window:
            parts = {window: words for window, words in parts.items() if window and windows_module.belongs_to(window, self.window)}
            return [self._paragraph(words, p) for words in parts.values()]
        return [p] if len(parts) < 2 else [self._paragraph(words, p) for words in parts.values()]

    def _in_front(self, frame) -> list:
        """Which parts of the chosen window are covered by other ones."""
        found, height, width = [], *frame.pixels.shape[:2]
        for w in frame.windows if self.window else ():
            if w.id == self.window:
                break
            if not windows_module.belongs_to(w.id, self.window):  # its own menus and dialogs do count
                left, top, right, bottom = watch.shifted(w.rect, -frame.area["left"], -frame.area["top"])
                rect = max(left, 0), max(top, 0), min(right, width), min(bottom, height)
                if rect[0] < rect[2] and rect[1] < rect[3]:
                    found.append(rect)
        return found

    @staticmethod
    def _surroundings(frame, rect, size):
        """Where more of the same text would appear while it is still being typed."""
        x, y = round(1.5 * size), round(size)
        rect = watch.clip((rect[0] - x, rect[1] - y, rect[2] + x, rect[3] + y), frame.pixels)
        return rect, watch.cut(frame.pixels, rect).copy()

    def _look_out(self):
        """Runs in its own thread. A look at the screen can take long, for example while a whole menu is compared with what
        is known. If another page comes up meanwhile, the translations of the old one can't wait for that."""
        full_speed.this_thread_first()
        while self.shared_state.running:
            time.sleep(LOOKS_UP / 3)
            began = self.look_began
            if not began or time.perf_counter() - began < LOOKS_UP or self._capture is None or self.left_at or len(self.on_screen) < TOGETHER:
                continue
            try:
                self._take_off(self.on_screen)
            except Exception:
                logger.debug("The lookout failed", exc_info=True)  # the watching thread sees the same a moment later

    def _take_off(self, shown):
        with self.capture_lock:
            area, last = self.area, self.frame
            frame = self._capture_window(area) if self._capture and area else None
        if frame is None or last is None:
            return
        if frame.shot is last.shot:  # the watching thread has this picture too, but is stuck with it
            if not self.began_at or time.perf_counter() - self.began_at < STUCK or self.looked_out is frame.shot:
                return
            self.looked_out = frame.shot
        gone = {b.uid for b in shown if self._is_clearly_gone(b, frame)}
        shown = self.on_screen  # the watching thread may have been here meanwhile. What it took off already doesn't count
        decided = self.frame is not None and self.frame.taken_at > frame.taken_at and not self.began_at
        if sum(b.uid in gone for b in shown) >= TOGETHER and area == self.area and not decided:
            self.left_at = frame.taken_at
            say("the lookout saw another page", len(gone), "of", len(shown), "gone")
            self.signals.result.emit(area, [b for b in shown if b.uid not in gone])

    @timed
    def _merge(self, found, frame, moves):
        """Compare what was read with what is already known. Known text that the OCR missed or misread just stays:
        whether text is still there is decided by _follow, from the pixels."""
        now, whole = frame.taken_at, not frame.looked_closer
        self.merged_at = max(self.merged_at, now)
        if moves != self.moves and now < self.in_place_since:
            self.read_frame = None  # something moved in the meantime, so these positions may be wrong
            self.reads_again = True  # what pushed it away, such as a new message in a chat, still has to be read
            return
        new, previous = [], self.last_seen
        self.last_seen = ([] if whole else previous) + [(f.original, f.lines) for f in found]
        self.text_at = now if found else self.text_at
        for b in self.blocks if whole else ():
            b.readings += b.read_at < now
            nothing = b.read_at < now and not _covered_by(b.lines, [r for lines in (*(f.lines for f in found), *frame.unclear) for r in lines])
            b.unread = b.unread + 1 if nothing else 0
        in_doubt = [b for b in self.blocks if b.doubt_since and not b.outgoing and b.doubt_since <= now]
        if whole and self._is_another_page(found, now):  # such as a menu that opens while the hint of a game changes
            say("another page was read")
            self._remember_page()
            for b in self.blocks:
                self._hide(b, now)
            self.blocks, in_doubt = [], []
            self.page, self.turned_at = self.page + 1, now
            self._show()
        seen, styled_like = set(), {}
        if frame.unclear and whole:  # what is shown stays until the next reading, which follows at once
            unclear = {b.uid for b in self.blocks if not b.outgoing and _covered_by(b.lines, [r for lines in frame.unclear for r in lines]) > 0.5}
            seen |= unclear
            found = [f for f in found if not any(b.uid in unclear and _covered_by(f.lines, b.lines) > 0.5 for b in self.blocks)]
            self.reads_again = self.nudges = True
        # The first words of a caption, which are only shown until the longer text is translated
        shorter = {uid for b in self.blocks for uid in b.replaces} if self.subtitles else ()

        def is_sure(b):  # what only changed after this screenshot was taken still counts here
            return not b.outgoing and (not b.doubt_since or b.doubt_since > now)

        def same_place(a, b):
            return max(_covered_by(a.lines, b.lines), _covered_by(b.lines, a.lines)) > 0.5
        # What has to be measured now is measured in the background, and then it comes here again: a page may turn at any moment
        in_background = self.helpers is not None and not self.subtitles and not frame.measured
        still_here = []  # one answer for the whole page, found out when it is needed

        def page_is_here():
            """Whether most of a menu is where it was. Then a label that isn't there has only floated a little further."""
            if not still_here:
                there = [self._is_there(f)[0] != watch.GONE for f in found if f.watched is not None]
                still_here.append(len(there) >= MENU and sum(there) > 0.6 * len(there))
            return still_here[0]
        for f in found:
            if self.left_at:
                self.read_frame, self.reads_again = None, True
                return  # what is read here is of the last page. Hiding its translations can't wait
            if f.watched is None:  # it was known when the reading started. Is it still?
                old = next((b for b in self.blocks if is_sure(b) and b.original == f.original and same_place(b, f)), None)
                if old:
                    old.confirmed |= now - old.read_at >= CONFIRM_AFTER
                    old.settled = True  # read the same way twice
                    seen.add(old.uid)
                    continue
                if any(h.hidden_since > now and h.original == f.original and same_place(h, f) and
                       not h.watched.is_at(self.frame.pixels, 0, 0) for h in self.hidden):
                    self.read_frame = None
                    continue  # it went away meanwhile. Measuring a whole page again would keep the rest of it on the screen
                if now < self.turned_at:  # it was on the page before. The new one has to be read, and that can't wait
                    self.read_frame, self.reads_again = None, True
                    continue
                if in_background:
                    self.unmeasured.append(f.paragraph)
                    seen.update(b.uid for b in self.blocks if same_place(b, f))
                    continue
                frame.known = ()
                f = self._block(f.paragraph, frame)
                if f is None:
                    continue
            for b in self.blocks:
                guess = b.guessed and b.first_seen <= now and same_place(b, f)  # an older reading may be of the page before
                wrong_guess = guess and not _same_text(b.original, f.original)
                b.guessed = b.guessed and not guess
                if is_sure(b) and same_place(b, f) and (wrong_guess or self._has_new_number(b, f, frame, previous)):
                    b.doubt_since = now
                    in_doubt.append(b)
            stale = [b for b in self.blocks if (b in in_doubt or b.outgoing) and same_place(b, f)]
            sure = [b for b in self.blocks if is_sure(b) and
                    max(_covered_by(b.lines, f.lines), _covered_by(self._lines_now(b), f.lines)) > 0.5]
            fixed = [b for b in sure if b.translated and not self._continues(b, f)]
            grows = self.subtitles and any(self._goes_on(b, f) for b in sure + stale)
            if fixed and not grows and len(sure) + len(stale) > 1:  # only what changed may get another translation
                sure = fixed
                seen.update(b.uid for b in stale)
                rest = self._without(f, sure, frame)
                if rest and in_background:
                    self.unmeasured.append(rest)
                    seen.update(b.uid for b in self.blocks if same_place(b, f))
                f = self._block(rest, frame) if rest and not in_background else None
                if f is None:
                    for b in sure:
                        b.settled = True
                    continue
                stale, sure = [b for b in stale if same_place(b, f)], []
            seen.update(b.uid for b in stale)
            unsure = [b for b in stale if not b.outgoing]
            if unsure and _covered_by(f.lines, frame.disputed) > 0.5:  # its letters changed and it read differently: that is no slip
                self.reads_again = self.nudges = True
                continue
            agreed = _compact(f.original) in frame.agreed
            if len(unsure) == 1 and not agreed and self._may_be_a_wrong_number(unsure[0], f, previous):
                self.reads_again = self.nudges = True
                continue
            dot = next((b for b in unsure + [b for b in sure if not b.translated] + [h for h in self.hidden if same_place(h, f)]
                        if _has_extra_dots(b, f)), None)
            if dot:  # a spark beside the letters was read as one, and it has moved on
                f.settled, f.replaces = True, tuple(b.uid for b in sure + stale)
                self.blocks = [b for b in self.blocks if b is not dot]
                stale, sure, unsure = [[b for b in group if b is not dot] for group in (stale, sure, unsure)]
            same = next((b for b in unsure if len(unsure) == 1 and self._reads_the_same(b, f)), None)
            if same:
                same.settled |= _only_letters(f.original) == _only_letters(same.original)  # the same way twice
                self.reads_again |= bool(same.doubt_since)
                self.nudges |= bool(same.doubt_since)
                continue
            f.replaces = tuple(b.uid for b in sure + stale)
            known = [r for b in self.blocks if is_sure(b) and b.uid not in shorter for r in self._lines_now(b)]
            again = agreed or any((len(_compact(f.original)) == len(_compact(t)) and _may_be_a_slip(f.original, t, True) or
                                   len(_only_letters(t)) > 1 and _only_letters(f.original) == _only_letters(t)) and
                                  _covered_by(f.lines, lines) > 0.5 for t, lines in previous)  # the same way twice
            covered = _covered_by(f.lines, known)
            # Not translated yet, and since then something else was read twice: the first reading was wrong
            wrong_at_first = again and len(sure) == 1 and not sure[0].translated and \
                _only_letters(f.original) != _only_letters(sure[0].original)
            f.settled |= wrong_at_first
            if any(b.translated and _only_letters(b.original) == _only_letters(f.original) for b in sure) or \
                    self._is_a_piece(f, filter(is_sure, self.blocks)):
                continue  # its letters are still there, only the box around them is a little different this time
            if covered >= 0.7 and not wrong_at_first and not self._has_grown(f, covered, sure, again, now) and \
                    not self._was_misread(f, [b for b in sure if b.uid not in shorter], previous):
                for b in sure:  # a slip in between doesn't matter when it reads as it did at first
                    b.settled |= again or _only_letters(f.original) == _only_letters(b.original)
                continue
            if self.subtitles:
                self._continue_line(f, sure + stale)
            back = next((h for h in self.hidden if h.translated and same_place(h, f) and
                         (_only_letters(h.original) == _only_letters(f.original) or  # or only misread
                          _may_be_a_slip(h.original, f.original) and h.watched.is_at(self.frame.pixels, 0, 0))), None)
            if back and back.hidden_since <= self.turned_at and back.watched.sways(self.frame.pixels):
                back = None  # another page's label that says the same, a little further. It has its own place
            if back and self._is_cut_off(back, self.frame):
                continue  # a window covers a part of its letters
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
            if any(0 <= now - t < 2 * CLOSES_FOR and text == _only_letters(f.original) for t, text in self.closed_texts):
                self.read_frame = None  # the last faint picture of a window that fades out
                continue
            if len(f.lines) > 1 and any(0 <= now - t < CLOSES_FOR and _covered_by(f.lines, [rect]) for t, rect in self.closed_windows):
                self.read_frame = None  # it may be a line of the page together with one of the window that is fading out
                continue
            state, some_text = self._is_there(f)
            if state == watch.GONE and not (some_text and page_is_here() and _looks_alike(f, found)):
                continue  # it is already gone again
            if self._ends_at_a_moving_window(f, frame):
                self.read_frame = None  # there is more of this line by now, or less
                continue
            if any(f.size < 0.75 * h.size and _covered_by(f.lines, h.lines) > 0.6 and self._may_be_cut_off(h)
                   for h in self.hidden) or any(self._is_cut_through(h, f) for h in self.hidden):
                continue  # what sticks out from under a window: only a part of the letters, so it reads as nonsense
            if any(h.translated and self._is_short_title(h, len(found)) and f.size < 0.8 * h.size and now - max(h.hidden_since, h.outgoing) < 1.2 and
                   _covered_by(f.lines, h.lines) > 0.6 for h in self.hidden + stale):
                self.read_frame = None  # the next one is still coming up, so only a part of its letters can be read
                continue
            old = self._reuse(f, stale)
            # A label of an earlier page that says the same is another one, so it has its own place
            sways = 1 if old and old.hidden_since and old.hidden_since <= self.turned_at else watch.SWAY * f.size if old else 0
            if old and all(abs(x - y) <= sways for x, y in zip(looks.union(old.lines), looks.union(f.lines))):
                f.x, f.y, f.w, f.h, f.lines = old.x, old.y, old.w, old.h, old.lines  # in exactly the same place
                if f.look and old.look:
                    styled_like[f.uid] = old
                if old.translated == f.translated:
                    f.spot = old.spot
            for b in stale:
                b.outgoing = b.outgoing or now
            new.append(f)
        for f in new:  # those are corrected while they are followed
            f.outdated |= self._looks_different(f, frame, self.frame)
        self.fruitless = 0 if new else self.fruitless + whole
        if blends_in() and new:
            existing = [b.look for b in self.blocks if b.look]
            styled = [f.look for f in new]
            earlier = [self.styles.get(f.original) for f in new]
            for i, (f, e) in enumerate(zip(new, earlier)):
                if e and max(f.size, e.size) < 1.3 * min(f.size, e.size):
                    f.font_px = f.font_px or e.font_px
                    styled[i] = replace(looks.with_style(f.look, e.size, e.color), slant=e.slant, bold=e.bold)
                    existing.append(styled[i])
            fresh = [i for i, look in enumerate(styled) if look is new[i].look]
            for i, look in zip(fresh, looks.match_styles([styled[i] for i in fresh], existing)):
                styled[i] = look
            if len(new) >= MENU:
                styled = looks.like_the_page(styled)
            looks.set_alignment(styled + [b.look for b in self.blocks if b.look], frame.pixels.shape[1])
            for f, look in zip(new, styled):
                old = styled_like.get(f.uid)
                f.look = looks.with_background(old.look, look) if old else look
        for b in in_doubt if whole else ():
            if b.uid not in seen:
                b.misses += 1
                # The letters changed, and repeatedly there was nothing to read: it is gone
                if b.misses >= (3 if self._is_busy(b, now) or b.watched.text_here(self.frame.pixels) else 2):
                    self.blocks = [o for o in self.blocks if o is not b]
                    self._hide(b, now)
        # A color that was measured wrong may be there without the letters. One word in front of a game is easy to read again,
        # except for a single letter
        for b in [b for b in self.blocks if b.unread >= UNREAD and not b.outgoing]:
            if self._is_short_title(b, len(self.blocks)) and len(self.blocks) <= ALONE and len(_only_letters(b.original)) > 1:
                self.blocks = [o for o in self.blocks if o is not b]
                self.remembered.pop(self._key_of(b), None)  # or that color would bring it back
                self.remembered_bytes.pop(self._key_of(b), None)
                self.dirty |= bool(b.translated)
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

    def _measure_again(self, paragraphs, frame, moves):
        """Texts that were known when the reading started, so nobody measured them, but that went away since then."""
        frame.known, frame.looked_closer, frame.measured = (), True, True
        return self._refresh_looks([f for f in (self._block(p, frame) for p in paragraphs) if f], frame), frame, moves

    @staticmethod
    def _looks_different(f, frame, later) -> bool:
        """Whether a window faded out behind this text, for example, since `frame` was read. Its letters are still there."""
        if f.look is None or later is frame or later is None or later.pixels.shape != frame.pixels.shape or \
                not f.watched.is_at(later.pixels, 0, 0):
            return False
        area = watch.clip(f.watched.rect, frame.pixels)
        return np.percentile(watch.difference(watch.cut(frame.pixels, area), watch.cut(later.pixels, area)), 95) > 3

    def _refresh_looks(self, found, frame) -> list:
        """The covers need the colors that are there now. Measured before the watching thread gets to know about these texts."""
        later = self.frame

        def refresh(f):
            if f.watched is None:
                return
            if self._looks_different(f, frame, later) and (f.look.patch is None or self.was_calm):
                look = looks.read_look(later.rgb, f.lines, f.size, f.vertical)
                if look:
                    look.letters = None
                    f.look = look
            if self.helpers and not self.subtitles and self.was_calm:
                self._is_there(f, self.frame)
        if self.helpers and len(found) > 6:
            later.rgb  # made once, before they all want it
            list(self.helpers.map(refresh, found))
        else:
            for f in found:
                refresh(f)
        return found

    def _is_there(self, f, frame=None) -> tuple:
        """(what watch.compare says, whether there is any text if it is gone) for a text that was just read. A whole page of them
        takes a while, so that is found out before the watching thread gets them, and only looked at again where something changed."""
        frame = frame or self.frame
        at, *answer = f.checked or (0.0,)
        if not at or frame.taken_at - at > JUST_NOW and not self._nothing_new(f.watched.rect, at, at):
            state = f.watched.compare(frame.pixels)
            answer = state, state == watch.GONE and f.watched.text_here(frame.pixels)
            f.checked = frame.taken_at, *answer
        return tuple(answer)

    def _may_be_cut_off(self, h) -> bool:
        """Subtitles come and go by themselves, and the next one may repeat a word of the last. Elsewhere, a part of
        a hidden text is usually what sticks out from under a window."""
        return not self.subtitles or bool(h.on_top_changed) and h.on_top_changed > h.hidden_since - COVER_TIME

    def _is_asked(self, b) -> bool:
        return b.original in self.ahead or any(b.original in texts for texts in self.translating)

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
        so it is only believed if that character did change a little. Over a video, where that can't be told, and if
        several digits are different at once, it has to read the same number twice."""
        if not b.translated or _numbers(f.original) == _numbers(b.original) or \
                len(_compact(f.original)) != len(_compact(b.original)) or \
                not _may_be_a_slip(f.original, b.original, ignore_numbers=True):
            return False
        twice = _compact(f.original) in frame.agreed or any(_compact(text) == _compact(f.original) and _covered_by(f.lines, lines) > 0.5 for text, lines in previous)
        if b.watched.character_changed(frame.pixels):
            if twice or sum(x != y for x, y in zip(_compact(b.original), _compact(f.original))) == 1:
                return True
            self.reads_again = True
        return twice and self._is_busy(b, frame.taken_at) and not self.subtitles

    @staticmethod
    def _may_be_a_wrong_number(b, f, previous) -> bool:
        """A digit changed, but several are different in what was read: 82 became 31. The OCR may have misread one, so the
        old number stays until the next reading, right after this one. That one gets a picture that is moved a little:
        the OCR would read the same picture the same way."""
        old, new = _compact(b.original), _compact(f.original)
        return bool(b.translated) and len(old) == len(new) and _numbers(b.original) != _numbers(f.original) and \
            re.sub(r"\d", "0", old) == re.sub(r"\d", "0", new) and sum(x != y for x, y in zip(old, new)) > 1 and \
            any(_compact(text) == old and _covered_by(f.lines, lines) > 0.5 for text, lines in previous)

    @staticmethod
    def _is_a_piece(f, blocks) -> bool:
        """Whether the OCR only saw a part of a complicated character, such as the \u4eba in \u9451. The piece may stick out a little."""
        return any(b.translated and len(_compact(f.original)) < min(3, len(_compact(b.original))) and f.size <= 1.2 * b.size and _covered_by(
            f.lines, [(r[0] - 0.35 * b.size, r[1] - 0.35 * b.size, r[2] + 0.35 * b.size, r[3] + 0.35 * b.size) for r in b.lines]) >= 0.8
                   for b in blocks)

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
                    not _may_be_a_slip(f.original, b.original, ignore_numbers=True):
                return False  # another number, or really another text
            b.other, b.misses = f.original, 0
            return True  # it stays in doubt, so the next reading decides: a title may only have two other characters now
        f.watched.learn(b.watched)
        b.watched, b.doubt_since, b.misses, b.other = f.watched, 0.0, 0, ""
        return True

    def _has_grown(self, f, covered, parts, again, now):
        """Whether characters were added to known text. The OCR alone isn't proof: it often sees one more or less."""
        if any(_same_letters(f.original, b.original) for b in parts):
            return False
        if any(b.translated and _may_be_a_slip(f.original, b.original) for b in parts) and not again:
            self.reads_again |= any(self._changed_nearby(b) for b in parts)  # a short word may really have come up there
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
            f.hides = same.hides
            if max(f.size, same.size) < 1.3 * min(f.size, same.size):  # a button may say the same as the large title of its page
                f.font_px = same.font_px or same.spot.px
            return same
        for b in old:
            if _same_text(f.original, b.original, ignore_numbers=True) and _numbers(f.original) != _numbers(b.original):
                f.translated = _swap_numbers(b.original, f.original, b.translated) or ""
                if f.translated:
                    f.font_px = b.font_px or b.spot.px
                    if b in stale and len(f.translated) == len(b.translated):
                        f.spot = replace(b.spot, text=f.translated)  # exactly where the last number was
                    return b
        if f.original not in self.ahead_answers:  # that one was only read once until now
            f.translated = self._known_translation(self._key(f.original))
        return None

    def _known_translation(self, key) -> str:
        """From this session or an earlier one."""
        if key not in self.cache:
            self._look_up([key])
        return self.cache.get(key, "")

    def _look_up(self, keys):
        """Get the translations of earlier sessions, and note which texts have none, so that nobody looks again."""
        new = [k for k in keys if k not in self.cache and k not in self.not_saved]
        if self.effective_engine() == Offline.NAME:  # next to a game it needs a moment for every text
            words = {k: word for k in new if (word := menu_words.translation(k[3], *k[1:3]))}
            self.cache.update(words)
            new = [k for k in new if k not in words]
        if new:
            saved = remembered_translations.get_many(new)
            self.cache.update(saved)
            self.not_saved.update(k for k in new if k not in saved)

    def forget_translations(self):
        """The user cleared what was saved."""
        self.cache.clear()
        self.reset()

    def _swap_in(self, block):
        """A finished translation takes the place of the ones for the parts it consists of."""
        block.settled = True
        # When one text turned into several, they all have to be ready before the old translation goes
        block.waits = any(not b.translated and not b.failed and set(b.replaces) & set(block.replaces) and
                          block.uid not in b.replaces for b in self.blocks if b is not block)
        if not block.shown_at:
            block.shown_at = time.perf_counter()
            if block.first_seen:
                timings.note("From a new text to its translation", max(0.0, block.shown_at - block.first_seen))
        if block.replaces and not block.waits:
            block.released |= any(b.released for b in self.blocks if b.uid in block.replaces)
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
            (part in whole or _may_be_a_slip(f.original, h.original) or
             difflib.SequenceMatcher(None, part, whole).find_longest_match().size >= 0.6 * len(part))

    def _ends_at_a_moving_window(self, f, shot) -> bool:
        """Whether the line stopped at the edge of a window that was being dragged when the picture was taken."""
        x0, y0, x1, y1 = looks.union(f.lines)
        near = 1.2 * f.size
        for w in shot.windows:
            left, top, right, bottom = watch.shifted(w.rect, -self.area["left"], -self.area["top"])
            if w.id == self.window or left <= x0 and top <= y0 and right >= x1 and bottom >= y1:
                return False  # the window that the text is in
            if self.moved_windows.get(w.id, 0) >= shot.taken_at - MOVES_FOR and \
                    left < x1 + near and right > x0 - near and top < y1 + near and bottom > y0 - near:
                return True
        return False

    def _is_cut_through(self, h, f) -> bool:
        """Whether `f` is what sticks out of the hidden text `h` above, below or beside the edge of a window that
        cuts through its letters."""
        if _covered_by(f.lines, h.lines) <= 0.6 or _same_letters(f.original, h.original):
            return False
        i = 0 if h.vertical else 1  # across the direction of the text
        line, own = looks.union(f.lines), self._windows_over(f, self.frame.windows)[0]
        for handle, rect in self._windows_over(h, self.frame.windows)[0]:
            if own and handle == own[-1][0]:
                return False  # the window that the text is in
            w = rect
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
        came_together = b.first_seen >= self.turned_at > 0  # with a whole page, so nobody is typing it
        if not b.settled and self.frame.taken_at - b.read_at >= (SETTLE_MENU if came_together else SETTLE):
            b.settled = is_certain(b.paragraph) and not self._changed_nearby(b)  # otherwise it has to be read the same way twice, see _merge
        if not b.settled and not b.doubt_since and self.frame.taken_at - b.read_at >= ONCE_IS_ENOUGH and \
                any(o.outgoing for o in self.blocks if o.uid in b.replaces):
            b.settled = True  # the OCR often misses a single large letter, and what is shown until then is certainly wrong by now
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

    def _must_wait(self, b) -> bool:
        """Whether something else may be there by now, so that the next reading has to say what. Not if a light or a spark only
        passes over one label of a menu while the rest of it stands there as before."""
        if not b.doubt_since:
            return False
        page = [o for o in self.blocks if not o.outgoing and o.first_seen == b.first_seen]  # not what came up there since then
        return self.subtitles or len(page) < MENU or sum(bool(o.doubt_since) for o in page) > 0.3 * len(page) or \
            not b.watched.text_here(self.frame.pixels) or not _looks_alike(b, page)

    @timed
    def _translate_if_needed(self):
        several = self.effective_engine() == Offline.NAME
        if any(self.ahead_answers.values()) and \
                (ready := {b.original: answer for b in self.blocks if not b.translated and not b.early and (answer := self.ahead_answers.get(b.original))}):
            self._translated(ready)
        ready = {b.original: b.early for b in self.blocks if b.early and not b.translated and not self._must_wait(b) and self._is_settled(b)}
        if ready:
            self._translated(ready)
        if len(self.translating) >= (AT_ONCE if several else 1) or time.perf_counter() < self.blocked_until:
            return
        # A line that is still growing can be translated already, so the answer is there as soon as it may be shown
        ahead = self.subtitles and several and not offline_translator.held_up and self.frame.taken_at - self.asked_at >= AHEAD_EVERY
        waiting = [b for b in self.blocks if not b.translated and not b.early and not b.failed and
                   not self._must_wait(b) and (self._is_settled(b) or ahead)]
        if self.subtitles:
            replaced = {uid for b in self.blocks for uid in b.replaces}
            waiting = [b for b in waiting if b.uid not in replaced and not b.outgoing]
        elif several:
            # The offline translator can start before a text has been read a second time. Text that is being typed waits
            by_id = {b.uid: b for b in self.blocks}
            waiting += [b for b in self.blocks if not (b.translated or b.early or b.failed or b.settled or b.outgoing or self._must_wait(b))
                        and all(by_id[uid].translated for uid in b.replaces if uid in by_id)]
        if several or self.ahead:
            waiting = [b for b in waiting if not self._is_asked(b)]
        if not waiting:
            return
        places = [(b.original, b.x, b.y, b.w, b.h) for b in self.blocks]
        asked = {b.original for b in waiting}
        self._note_nearby([p for p in places if p[0] in asked], places)
        if self.effective_engine() == Offline.NAME:
            waiting = waiting[:OFFLINE_AT_ONCE]
        texts = list(dict.fromkeys(b.original for b in waiting))
        self._note_screen(texts)
        self.translating.append(texts)
        self.asked_at = self.frame.taken_at
        logger.info(f"Translate: {len(waiting)} new text block(s), sent as one request", extra=CONSOLE_ONLY)
        self._start(1, self._translate_all, texts, self.generation)

    def _translate_all(self, texts, generation):
        began = time.perf_counter()
        say("asked for", len(texts), sum(map(len, texts)))

        def ready(answers):
            say("answer", len(answers), sum(map(len, answers)), "after", round(time.perf_counter() - began, 3))
            self.answers.put((generation, "ready", (answers,)))
        if self.pools and self.effective_engine() != Offline.NAME:
            time.sleep(max(0.0, MIN_REQUEST_GAP - (time.perf_counter() - self.last_request_time)))
        self.on_ready = lambda text, translated: ready({text: translated})
        ready({t: a for t, a in zip(texts, self._translate(texts)) if a is not None})  # None: its page is gone
        if self.effective_engine() == Offline.NAME and not self.told_slow and offline_translator.is_slow():
            self.told_slow = True  # once until Moji is started again
            self.signals.slow.emit()
        elif self.effective_engine() == Offline.NAME and len(texts) >= TOGETHER and time.perf_counter() - began > SLOW_PAGE:
            self.slow_pages += 1
            if self.slow_pages == 3:  # the first ones may only be slow because the game is still loading
                self.signals.page_was_slow.emit()
        return texts

    @timed
    def _translated(self, answers):
        problem = next((t for t in answers.values() if t.startswith("⚠")), "")
        if problem != self.banner:
            self.banner = problem
            self.dirty = True
        if problem:
            return
        # Without a letter or a number in it, that is no translation, and the original would be covered by nothing
        answers = {t: a if re.search(r"\w", a) else "" for t, a in answers.items()}
        self.ahead_answers.update({t: a for t, a in answers.items() if t in self.ahead_answers})
        done = []
        for b in self.blocks + self.hidden:
            if b.original in answers and not b.translated and not self._must_wait(b):
                if answers[b.original] and not (self._is_line_ready(b) if self.subtitles else b.settled):
                    b.early = answers[b.original]  # shown as soon as it is certain, see _translate_if_needed
                    continue
                b.translated = answers[b.original]
                b.failed = not b.translated
                self.ahead_answers.pop(b.original, None)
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

    @timed
    def _show(self):
        if self.left_at:
            return  # another page is there already, and the next look finds out what of this is still true
        for b in [b for b in self.blocks if b.waits]:
            self._swap_in(b)
            self.dirty |= not b.waits
        self.dirty |= self._release()
        blocks = [b for b in self.blocks if b.translated and not b.waits and b.released]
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
        self._remember(blocks)
        for b in blocks:
            if not b.on_top and b.lines and self.frame:
                b.on_top = self._windows_over(b, self.frame.windows)
            if b.look:  # it should look the same when it comes back
                self.styles[b.original] = Style(b.look.size, b.look.color, b)
                self.styles.move_to_end(b.original)
        while len(self.styles) > CACHE_SIZE:
            self.styles.popitem(last=False)
        say("shown", len(blocks))
        self.on_screen = blocks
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
                advice += "Choose Chrome Screen AI under Text Reader in Settings > General."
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

    def _note_nearby(self, new, found):
        """Find what else is on the screen near each new text. A menu label is clearer next to the others. Both are
        lists of (text, x, y, width, height)."""
        nearby = {}
        for text, x, y, w, h in new:
            others = [(abs(x + w / 2 - x2 - w2 / 2) + abs(y + h / 2 - y2 - h2 / 2), other)
                      for other, x2, y2, w2, h2 in found if other != text]
            nearby[text] = [other for _, other in sorted(others)[:NEARBY_TEXTS]]
        # Earlier texts may still be waiting for their turn. Two threads use this, so it is replaced in one step
        self.nearby = dict([(t, n) for t, n in self.nearby.items() if t not in nearby][-50:]) | nearby

    def _note_screen(self, texts):
        """Texts that come up together are a new screen, and what was there before it says nothing about them."""
        if len(texts) > 2:
            self.of_a_screen = set(texts)
            self.recent.clear()

    def _note_recent(self, blocks):
        """Dialogue and subtitles appear a line or two at a time. A whole new screen isn't an earlier line."""
        if len(blocks) > 2:
            self.recent.clear()
            return
        for b in blocks:
            if b.original in self.of_a_screen:
                continue  # its answers come one by one
            if b.translated and not b.translated.startswith("⚠") and len(_compact(b.original)) > 3:
                if self.recent and _only_letters(b.original).startswith(_only_letters(self.recent[-1][0])):
                    self.recent.pop()  # the first words of the same caption
                self.recent.append((b.original, b.translated))

    def _context(self, text) -> str:
        return describe_context(text, list(self.recent), self.nearby.get(text, ()))

    def _engine_id(self) -> str:
        """Every quality level of the offline translator has its own answers."""
        engine = self.effective_engine()
        if engine != Offline.NAME:
            return f"{engine}: {config.local_ai_model}" if engine == LocalAI.NAME else engine
        now = time.perf_counter()
        if self.engine_known[0] != config.offline_quality or now - self.engine_known[1] > 1:  # it looks at files
            self.engine_known = config.offline_quality, now, offline_translator.usable_level()
        return f"{engine}: {self.engine_known[2]}, {PROMPTS_VERSION}"

    def _key(self, text):
        return self._engine_id(), config.translate_source_lang, config.translate_target_lang, text

    def _translate(self, texts):
        engine_name, src, tgt = self.effective_engine(), config.translate_source_lang, config.translate_target_lang
        keys = [self._key(t) for t in texts]
        missing = [t for k, t in zip(keys, texts) if not self._known_translation(k) and k not in self.cache]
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
                began = time.perf_counter()
                results = engine.translate_batch(missing, src, tgt, api_key)
                timings.note("Translating", time.perf_counter() - began)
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
            dropped = {t for t, r in zip(missing, results) if r is None}
            found = {k: r for t, r in zip(missing, results) for k in keys if k[3] == t and r is not None}
            self.cache.update(found)
            self.not_saved.difference_update(found)
            remembered_translations.add(found)
            while len(self.cache) > CACHE_SIZE:
                self.cache.popitem(last=False)
            if dropped:
                return [None if t in dropped else self.cache.get(k, "") for k, t in zip(keys, texts)]
        return [self.cache.get(k, "") for k in keys]
