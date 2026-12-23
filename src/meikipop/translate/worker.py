# meikipop/translate/worker.py
"""Background loop for translate mode.

Every few hundred milliseconds it screenshots the translate area (a dragged region or a
whole screen). When the picture changes it runs OCR, works out which bits of text are new
(ignoring small OCR jitter), translates only those, and sends the result to the overlay.
"""
import difflib
import logging
import re
import threading
import time
import unicodedata
from collections import OrderedDict, deque
from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image
from PyQt6.QtCore import QObject, pyqtSignal

from meikipop.config.config import config, IS_WAYLAND
from meikipop.translate.engines import ENGINES, get_engine, TranslationError, RateLimited, ModelNotReady, \
    GoogleFree, MicrosoftFree, Offline, LocalAI
from meikipop.dictionary.lookup import normalize_long_vowels
from meikipop.gui.ui_theme import display_name
from meikipop.ocr.ocr import DEFAULT_PROVIDER
from meikipop.translate.look import refresh, set_alignment, text_lines
from meikipop.translate.offline import describe_context, detect_language
from meikipop.utils.logger import CONSOLE_ONLY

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
MIN_REQUEST_GAP = 1.5      # seconds between two translation requests, at most
BACKOFF_START = 30         # first pause after a "too many requests" answer, doubling up to BACKOFF_MAX
BACKOFF_MAX = 300
JOINED = r'\u3040-\u30ff\u3400-\u9fff\uff00-\uffef'  # Japanese and Chinese, written without spaces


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


def blends_in() -> bool:
    """Whether translations are drawn over the text and made to look like the original."""
    return config.translate_style == "blend" and \
        not (config.translate_area == "region" and config.translate_display == "box")


def _overlaps(a: TranslatedBlock, x, y, w, h) -> bool:
    return not (a.x + a.w < x or x + w < a.x or a.y + a.h < y or y + h < a.y)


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
        self.reset()

    def reset(self):
        """Forget what's on screen, so the next scan translates again."""
        self.last_raw = None
        self.last_found = None
        self.last_image = None   # what was read last, and where the lines in it are (for the Blend In style)
        self.last_lines = {}
        self.pending_signature = None
        self.seen_blocks = []
        self.blocks = []
        self.recent.clear()
        self.nearby = {}
        self.empty_since = None
        self.warning = ""  # shown instead of translations, because the OCR engine can't read the language
        self.last_request_time = 0.0
        self.blocked_until = 0.0
        self.backoff = 0

    def run(self):
        logger.debug("Translate thread started.")
        while self.shared_state.running:
            try:
                area = get_translate_area() if (config.translate_enabled and config.is_enabled) else None
                if not area:
                    time.sleep(0.3)
                    continue
                self._tick(area)
            except Exception:
                logger.exception("Error in translate loop. Continuing...")
                time.sleep(1)
            time.sleep(max(config.translate_interval_seconds, 0.2))

    def _read_area(self, area):
        """OCR the area; reuse the last result when the picture hasn't changed."""
        with mss.mss() as sct:
            shot = sct.grab(area)
        if shot.raw == self.last_raw and self.last_found is not None:
            return self.last_found
        self.last_raw = shot.raw
        img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
        with self.ocr_processor.ocr_lock:
            backend = self.ocr_processor.ocr_backend
            paragraphs = backend.scan(img) if backend else None
        if paragraphs is None:
            return None
        self.last_image = cv2.cvtColor(np.frombuffer(shot.bgra, np.uint8).reshape(shot.height, shot.width, 4),
                                       cv2.COLOR_BGRA2RGB) if blends_in() else None
        self.last_lines = {}
        found = []
        for p in paragraphs:
            text = _clean(p.full_text)
            if not _has_source_text(text):
                continue
            b = p.box
            position = (b.center_x - b.width / 2, b.center_y - b.height / 2, b.width, b.height)
            found.append((text, *position))
            self.last_lines[position] = p
        found.sort(key=lambda f: (round(f[2], 2), f[1]))
        self.last_found = found
        return found

    def _update_looks(self, blocks) -> bool:
        """Blend In style: find out what the text looks like now. Returns True if that visibly changed."""
        if self.last_image is None:
            return False
        changed = False
        height, width = self.last_image.shape[:2]
        for block in blocks:
            paragraph = self.last_lines.get((block.x, block.y, block.w, block.h))
            if paragraph is None:
                continue
            look = refresh(self.last_image, *text_lines(paragraph, width, height), block.look)
            if look is not block.look:
                block.look = look
                changed = True
        if changed:
            set_alignment([b.look for b in blocks if b.look], width)
        return changed

    def _tick(self, area):
        now = time.perf_counter()
        if now < self.blocked_until:
            return  # paused after "too many requests"; the overlay already says so
        if self._cannot_read_korean(area):
            return
        found = self._read_area(area)
        if found is None:
            return

        if not found:
            if self.blocks and config.translate_hide_when_empty:
                self.empty_since = self.empty_since or time.perf_counter()
                if time.perf_counter() - self.empty_since > 1.0:
                    self.blocks = []
                    self.signals.result.emit(area, [])
            return
        self.empty_since = None

        # Reuse translations for text that's (almost) the same as last time, in the same place.
        # New blocks wait until they appear the same way on two reads in a row (so typewriter text
        # settles), without letting one ticking timer block the rest of the screen.
        new_blocks, to_translate, renumbered = [], [], False
        for text, x, y, w, h in found:
            match = next((b for b in self.blocks if b.translated and not b.translated.startswith("⚠")
                          and _overlaps(b, x, y, w, h) and _same_text(text, b.original, ignore_numbers=True)), None)
            if match and _numbers(text) == _numbers(match.original):
                new_blocks.append(TranslatedBlock(match.original, match.translated, x, y, w, h, match.look))
                continue
            swapped = _swap_numbers(match.original, text, match.translated) if match else None
            if swapped is not None:
                new_blocks.append(TranslatedBlock(text, swapped, x, y, w, h, match.look))
                renumbered = True
                continue
            settled = any(_overlaps(TranslatedBlock("", "", sx, sy, sw, sh), x, y, w, h)
                          and _same_text(text, st, ignore_numbers=True) for st, sx, sy, sw, sh in self.seen_blocks)
            if not settled:
                continue
            block = TranslatedBlock(text, "", x, y, w, h)
            new_blocks.append(block)
            to_translate.append(block)
        self.seen_blocks = found

        unchanged = not to_translate and not renumbered and len(new_blocks) == len(self.blocks)
        if to_translate:
            wait = MIN_REQUEST_GAP - (time.perf_counter() - self.last_request_time)
            if wait > 0:
                time.sleep(wait)
            logger.info(f"Translate: {len(to_translate)} new text block(s), sent as one request",
                        extra=CONSOLE_ONLY)
            self._note_nearby(to_translate, found)
            for block, translated in zip(to_translate, self._translate([b.original for b in to_translate])):
                block.translated = translated
            self._note_recent(to_translate)
        if self._update_looks(new_blocks):
            unchanged = False
        self.blocks = new_blocks
        if not unchanged:
            self.signals.result.emit(area, list(new_blocks))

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
            self.warning = warning
            self.blocks = []
            self.last_raw = None  # read the screen again, also if it hasn't changed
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
        self.nearby = {}
        for b in blocks:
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
                self.recent.append((b.original, b.translated))

    def _context(self, text) -> str:
        return describe_context(text, list(self.recent), self.nearby.get(text, ()))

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
                results = engine.translate_batch(missing, src, tgt, api_key)
                self.backoff = 0
            except ModelNotReady as e:
                # First use: the offline model is downloading. Check again shortly.
                self.blocked_until = time.perf_counter() + 2
                self.pending_signature = None
                return [f"⚠ {e}"] + [""] * (len(texts) - 1)
            except RateLimited as e:
                # Back off instead of hammering the service (which only makes the block last longer)
                self.backoff = min(max(BACKOFF_START, self.backoff * 2), BACKOFF_MAX)
                self.blocked_until = time.perf_counter() + self.backoff
                self.pending_signature = None
                msg = (f"{e}. Pausing for {self.backoff}s, then trying again. "
                       f"Tip: a smaller box or a DeepL key avoids this.")
                logger.warning(msg)
                self.signals.error.emit(msg)
                return [f"⚠ {msg}"] + [""] * (len(texts) - 1)
            except TranslationError as e:
                logger.error(str(e))
                self.signals.error.emit(str(e))
                self.blocked_until = time.perf_counter() + 10
                self.pending_signature = None
                return [f"⚠ {e}"] + [""] * (len(texts) - 1)
            for t, r in zip(missing, results):
                self.cache[(engine_name, config.translate_source_lang, tgt, t)] = r
            while len(self.cache) > CACHE_SIZE:
                self.cache.popitem(last=False)
        return [self.cache.get(k, "") for k in keys]
