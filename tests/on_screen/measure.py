"""Compares what Moji drew with what could really be read on the screen at that moment.

Both are lists of moments: `truth` has the texts that the test windows showed from then on, and `drawn` has what
Moji's overlay showed from then on. Nothing here needs a screen, so tests/test_on_screen_measure.py can test it."""
import difflib
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from statistics import median

import numpy as np

SEEN = 0.005        # seconds. Shorter than this can't be seen: a new picture reaches the screen every 4 to 16 ms
COVERS = 0.5        # a translation counts as shown when Moji has drawn over at least this part of the text
MOVED = 1.0         # pixels
# The same text drawn again is the same to the last pixel, so any real difference counts
PIXEL_CHANGE, CHANGED_SHARE = 24, 0.002
WINDOW_CHANGE = 24  # how much (0-255) the screen itself changes at least where another window comes or goes
FOLLOWS = 0.6       # seconds in which a cover may still take on a background that changed, such as a window's shadow


@dataclass
class Item:
    """One translation in the overlay. Places are in pixels of a screenshot of the region."""
    original: str       # what the OCR read
    translated: str
    size: int
    color: tuple
    place: tuple        # where the translation is drawn: left, top, right, bottom
    over: tuple         # the text that it was made for


@dataclass
class Drawn:
    """Everything Moji showed from this moment on. No items: nothing."""
    t: float
    items: list = field(default_factory=list)
    picture: object = None    # height x width x 4, premultiplied, or None in tests
    screen: object = None     # the screenshot that it belongs to: height x width x 4


class Delay(tuple):
    """(text, seconds that it waited for its translation, "whole text" or "first words"), and `since` when."""

    def __new__(cls, text, seconds, what, since):
        delay = super().__new__(cls, (text, seconds, what))
        delay.since = since
        return delay


@dataclass
class Problem:
    kind: str           # "flicker", "changed", "left behind" or "missing"
    t: float
    seconds: float
    text: str
    detail: str = ""


def letters(text):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text))


def same(read, real, growing=False) -> bool:
    """Whether the OCR read this text. It may have a few letters wrong, but no numbers."""
    a, b = letters(read), letters(real)
    if not a or re.findall(r"\d+", a) != re.findall(r"\d+", b):
        return False
    if growing:  # the first words of it
        b = b[:len(a)]
    return difflib.SequenceMatcher(None, a, b).ratio() > 0.6


def _is_own(item, life) -> bool:
    x = life.text
    if life.before is not None and life.before.text["growing"] and not x["growing"] and \
            abs(len(letters(item.original)) - len(letters(x["text"]))) > 1:
        return False  # its last words are still missing
    return same(item.original, x["text"], x["growing"])


def _shared(a, b):
    return max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))


def _area(a):
    return max(0, a[2] - a[0]) * max(0, a[3] - a[1])


def in_place(over, rect) -> bool:
    return _shared(over, rect) >= 0.4 * max(min(_area(over), _area(rect)), 1)


def _cut(picture, rect):
    x0, y0, x1, y1 = (max(0, round(v)) for v in rect)
    return picture[y0:y1, x0:x1]


def _visible(drawn, rect) -> bool:
    """Whether Moji really drew something there, and doesn't only say so."""
    if drawn.picture is None:
        return True
    part = _cut(drawn.picture, rect)[..., 3]
    return bool(part.size) and float((part > 128).mean()) >= COVERS


def _background_change(a, b, rect) -> float:
    """How much (0-255) the test window itself looks different there, for example in the shadow of another window."""
    if a.screen is None or b.screen is None or a.screen is b.screen:
        return 0
    around = rect[0] - 12, rect[1] - 12, rect[2] + 12, rect[3] + 12
    x, y = (_cut(d.screen, around).astype(np.int16) for d in (a, b))
    if x.shape != y.shape:
        return 255
    return float(np.percentile(np.abs(x - y).max(axis=2), 98)) if x.size else 0


def _picture_change(a, b, rect, earlier=(), others=()) -> float:
    """How much (0-255) what Moji drew looks different there. 0 if that is too little to see. Moji must not draw over
    another window that comes over a part of the translation, so what it leaves free there doesn't count, and neither do
    the places of the translations next to it (`others`). `earlier`: what was shown just before."""
    if a.picture is None or b.picture is None or a.picture is b.picture:
        return 0
    x, y = _cut(a.picture, rect).astype(np.int16), _cut(b.picture, rect).astype(np.int16)
    if x.shape != y.shape:
        return 255
    change = np.abs(x - y).max(axis=2)
    seen = change > PIXEL_CHANGE
    if b.screen is not None and seen.any():
        now, free = _cut(b.screen, rect).astype(np.int16), (x[..., 3] == 0) | (y[..., 3] == 0)
        for d in earlier:
            if d.screen is not None and d.screen.shape == b.screen.shape:
                window = np.abs(_cut(d.screen, rect).astype(np.int16) - now).max(axis=2) > WINDOW_CHANGE
                for _ in range(3):  # Moji compares pieces of 8 pixels, so it may leave that much more free
                    window[:, :-2] |= window[:, 2:]
                    window[:, 2:] |= window[:, :-2]
                    window[:, :-1] |= window[:, 1:]
                    window[:, 1:] |= window[:, :-1]
                seen &= ~(free & window)
    left, top = max(0, round(rect[0])), max(0, round(rect[1]))
    for x0, y0, x1, y1 in others:
        seen[max(0, round(y0) - top - 6):max(0, round(y1) - top + 6), max(0, round(x0) - left - 6):max(0, round(x1) - left + 6)] = False
    return float(np.median(change[seen])) if x.size and seen.mean() > CHANGED_SHARE else 0


class Span:
    """Something that goes on for a while. Gives its start and length when it ends."""

    def __init__(self):
        self.since, self.about = None, None

    def update(self, on, t, about=None):
        ended = None
        if on and self.since is None:
            self.since, self.about = t, about
        elif not on and self.since is not None:
            ended = (self.since, t - self.since, self.about)
            self.since = self.about = None
        return ended


class Life:
    """One text, from when it appears in a place until it goes away or changes."""

    def __init__(self, key, text, t, before=None):
        self.key, self.text, self.start, self.before = key, text, t, before
        self.first = None      # when its translation came up
        self.end = None
        self.last = None       # (item, Drawn) shown last
        self.gap = Span()
        self.left_over = ()    # where translations of it were when it moved a little: those don't count as its own
        self.before_now = []   # (until when, Drawn) shown in the last moments: backgrounds fade in many steps


def measure(truth, drawn, end):
    """`truth` is a list of (t, [text as stage.py sends it]). Returns the problems and the delays in seconds."""
    truth, drawn = sorted(truth, key=lambda x: x[0]), sorted(drawn, key=lambda d: d.t)
    problems, appear, vanish, lives = [], [], [], []
    now_lives = {}             # key -> Life
    extra = {}                 # (original, place) -> Span: translations that belong to no text
    gone_at = []               # when texts went away with nothing in their place: (t, text, rect)
    times = sorted({t for t, _ in truth} | {d.t for d in drawn if truth and truth[0][0] < d.t < end} | {end})
    i = j = -1
    texts, shown = [], Drawn(0)

    def note(kind, span, text, detail=""):
        if span and span[1] >= SEEN:
            problems.append(Problem(kind, span[0], span[1], text, detail))

    def end_gap(life, on, t, why=""):
        gap = life.gap.update(on, t, why)
        note("flicker", gap, life.text["text"], gap[2] if gap else "")

    def close(life, t):
        life.end = t
        end_gap(life, False, t)

    for t in times:
        while i + 1 < len(truth) and truth[i + 1][0] <= t:
            i += 1
            texts = [x for x in truth[i][1] if not x["covered"]]
            keys = {x["key"]: x for x in texts}
            moved = {key for key, life in now_lives.items() if key in keys and keys[key]["text"] == life.text["text"] and
                     max(abs(a - b) for a, b in zip(keys[key]["rect"], life.text["rect"])) > 3}
            for key, life in list(now_lives.items()):
                x = keys.get(key)
                if x is None or (x["text"], x["rect"]) != (life.text["text"], life.text["rect"]):
                    close(now_lives.pop(key), t)
                    follows = x is not None and x["slot"]  # a text that follows it in the same place
                    if not follows:
                        gone_at.append((t, life.text))
                        life.follower = None
                    else:
                        now_lives[key] = life.follower = Life(key, x, t, life)
                        lives.append(life.follower)
            for key, x in keys.items():
                if key not in now_lives:
                    now_lives[key] = Life(key, x, t)
                    if key in moved:
                        now_lives[key].left_over = tuple(item.over for item in shown.items)
                    lives.append(now_lives[key])
        while j + 1 < len(drawn) and drawn[j + 1].t <= t:
            j += 1
            shown = drawn[j]
        if t >= end:
            break

        belongs = set()
        for life in now_lives.values():
            x = life.text
            here = [n for n, item in enumerate(shown.items) if in_place(item.over, x["rect"])]
            own = [n for n in here if _is_own(shown.items[n], life)]
            belongs.update(own)
            # The words that were translated so far must be covered. New ones can still be seen until they are too
            own = [n for n in own if shown.items[n].over not in life.left_over]
            visible = any(_visible(shown, shown.items[n].over if x["growing"] else x["rect"]) for n in own)
            if visible:
                item = shown.items[own[0]]
                if life.first is None:
                    life.first = t
                elif life.last:
                    whole = (*map(min, x["rect"][:2], item.place), *map(max, x["rect"][2:], item.place[2:]))
                    if life.last[1] is not shown:
                        life.before_now = [x for x in life.before_now if t - x[0] < FOLLOWS] + [(t, life.last[1])]
                    earlier = [d for _, d in life.before_now]
                    background = max((_background_change(d, shown, whole) for d in earlier), default=0)
                    others = [i.place for d in (life.last[1], shown) for i in d.items if i.original not in (item.original, life.last[0].original)]
                    what = _difference(life.last, (item, shown), x, background, earlier, others)
                    if what:
                        problems.append(Problem("changed", t, 0, x["text"], what))
                life.last = item, shown
            before = life.before
            # Until its translation is ready, the one of the text before it stays
            waiting = life.first is None and before is not None and _had_translation(before)
            if waiting:
                old = [n for n in here if _belongs_to_earlier(shown.items[n], before)]
                belongs.update(old)
                end_gap(life, not any(_visible(shown, shown.items[n].over) for n in old), t,
                        "nothing between the old and the new translation")
            else:
                end_gap(life, life.first is not None and not visible, t, "no translation while the text was still there")
        others = {}
        for n, item in enumerate(shown.items):
            if n not in belongs:
                others[item.original, tuple(round(v) for v in item.over)] = item
        for key, item in others.items():
            extra.setdefault(key, Span()).update(True, t, item)
        for key, span in extra.items():
            if key not in others:
                _note_extra(span.update(False, t), gone_at, vanish, problems)
    for life in now_lives.values():
        close(life, end)
    for span in extra.values():
        _note_extra(span.update(False, end), gone_at, vanish, problems)
    _note_delays(lives, appear, problems)
    late = {id(text) for _, text, _ in vanish}
    vanish += [(t, text, 0.0) for t, text in gone_at
               if id(text) not in late and any(x.text is text and _had_translation(x) for x in lives)]
    return problems, appear, [(text["text"], seconds) for _, text, seconds in vanish]


def _had_translation(life):
    """Whether a translation was on the screen when this text ended, its own or an earlier one that still stayed."""
    return life.first is not None or life.before is not None and _had_translation(life.before)


def _belongs_to_earlier(item, life):
    while life is not None:
        if same(item.original, life.text["text"], life.text["growing"]):
            return True
        life = life.before
    return False


def _difference(before, now, text, background=0, earlier=(), others=()):
    """What changed about a translation although its text didn't. "" if nothing did."""
    (a, drawn_a), (b, drawn_b) = before, now
    if a is b:
        return ""
    what = []
    if a.translated != b.translated:
        if text["growing"] and a.original != b.original:
            return ""  # more words of it were read
        what.append(f"wording: {a.translated!r} became {b.translated!r}")
    if a.size != b.size:
        what.append(f"font size: {a.size} became {b.size}")
    if a.color != b.color:
        what.append(f"color: {a.color} became {b.color}")
    if max(abs(x - y) for x, y in zip(a.place, b.place)) > MOVED and a.translated == b.translated:
        what.append(f"place: {_whole(a.place)} became {_whole(b.place)}")
    # A cover takes on the background, so it may change as much as that did
    if not what and text["plain"] and _picture_change(drawn_a, drawn_b, a.place, earlier, others) > 2.5 * background:
        what.append("it was drawn differently")
    return ", ".join(what)


def _whole(place):
    return tuple(round(v) for v in place)


def _note_extra(span, gone_at, vanish, problems):
    """A translation that belonged to no text for a while. Right after its text went away that is the delay."""
    if not span or span[1] < SEEN:
        return
    since, seconds, item = span
    text = next((x for t, x in reversed(gone_at) if abs(t - since) < 0.001 and
                 same(item.original, x["text"], x["growing"]) and in_place(item.over, x["rect"])), None)
    if text is not None:
        vanish.append((since, text, seconds))
    else:
        problems.append(Problem("left behind", since, seconds, item.original,
                                f"{item.translated!r} was drawn where that text wasn't"))


def _note_delays(lives, appear, problems):
    """How long each text waited for its translation. Growing texts count once for their first words and once for
    the whole text, from the moment it was complete."""
    first_words = {}
    for life in lives:
        x = life.text
        if x["growing"] or life.before is not None and life.before.text["growing"]:
            start = life
            while start.before is not None and start.before.text["growing"]:
                start = start.before
            if id(start) not in first_words and life.first is not None:
                first_words[id(start)] = True
                appear.append(Delay(x["text"], life.first - start.start, "first words", start.start))
            if x["growing"]:
                continue
        if life.first is not None:
            appear.append(Delay(x["text"], life.first - life.start, "whole text", life.start))
        elif life.end - life.start > 1.0:
            problems.append(Problem("missing", life.start, life.end - life.start, x["text"], "it was never translated"))


# ---- a result that people can read ----

@dataclass
class Limits:
    """More than this is a failure. Flickers, changes and missing translations are never allowed."""
    appear: float
    vanish: float


def summary(problems, appear, vanish, limits):
    count = defaultdict(int)
    for p in problems:
        count[p.kind] += 1
    for text, seconds in vanish:
        if seconds > limits.vanish:
            count["left behind"] += 1
    whole = [s for _, s, what in appear]
    gone = [s for _, s in vanish]
    late = [x for x in appear if x[1] > limits.appear]
    return dict(flickers=count["flicker"], changed=count["changed"], left_behind=count["left behind"],
                missing=count["missing"], late=len(late), texts=len(whole),
                appear=[round(median(whole), 3), round(max(whole), 3)] if whole else [None, None],
                vanish=[round(median(gone), 3), round(max(gone), 3)] if gone else [None, None])


def passed(result) -> bool:
    return bool(result["texts"]) and not any(result[k] for k in ("flickers", "changed", "left_behind", "missing", "late"))
