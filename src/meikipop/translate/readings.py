# meikipop/translate/readings.py
"""Remembers how each text on the screen was read, so that one text keeps one reading.

The letters of a game's menu are slanted, glow and have pictures moving behind them, so the OCR reads the same label in several
ways: ドゥームズデイ was also read as ドゥームズディ, ドゥームステイ and ドゥームメディ. Each of them would get a translation of its own."""
import difflib
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field, replace

MOST_DIFFERENT = 0.3    # up to this part of the letters may be read differently, when their shapes are alike
REMEMBER = 90           # seconds without seeing a text until its readings are forgotten
IN_A_ROW = 4            # another reading this often in a row: the text itself changed a little
AWAY = 2                # readings without a text until it counts as gone. What comes up there next is a text of its own
DOUBTFUL_AFTER = 5      # readings after which a text that is read differently every time counts as unreadable
UNSURE = 0.5            # the OCR's own certainty (0 to 1). Below this it saw a picture, not a text
# The same for one or two letters, which it often sees in drawings. 図鑑 in a glowing menu had 0.84. A drawn ladder was read as 目 with
# up to 0.96, and 19 of 20 real single letters have more
UNSURE_SHORT = {1: 0.97, 2: 0.8}
CERTAIN = 0.97          # when a letter is read wrongly, the OCR is hardly ever this certain of it. Of the right ones it nearly always is
SMALL = str.maketrans("ァィゥェォッャュョヮぁぃぅぇぉっゃゅょゎ一―−-－", "アイウエオツヤユヨワあいうえおつやゆよわーーーーー")


def letters(text: str) -> str:
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text))


def shape(text: str) -> str:
    """Letters that differ only in small marks or in size become the same: デ テ, ィ イ, パ ハ."""
    plain = unicodedata.normalize("NFKC", text).translate(SMALL)
    if not re.search(r"[\uac00-\ud7a3]", plain):  # taking Korean syllables apart would only make them longer
        plain = re.sub(r"[\u3099\u309a]", "", unicodedata.normalize("NFD", plain))
    return re.sub(r"[^\wー]+|_", "", plain)


def alike(a: str, b: str) -> bool:
    """Whether these can be two readings of the same text. Another number is another text, and so is one that goes on."""
    if a == b:
        return True
    if re.findall(r"\d+", unicodedata.normalize("NFKC", a)) != re.findall(r"\d+", unicodedata.normalize("NFKC", b)):
        return False
    x, y = shape(a), shape(b)
    if x == y:
        return bool(x)
    if min(len(x), len(y)) < 3 or x.startswith(y) or y.startswith(x):
        return False  # being typed, or too short to tell
    different = sum(max(i2 - i1, j2 - j1) for tag, i1, i2, j1, j2 in
                    difflib.SequenceMatcher(None, x, y, False).get_opcodes() if tag != "equal")
    return different <= max(1, int(MOST_DIFFERENT * max(len(x), len(y))))


def certainty(p) -> float:
    """How certain the OCR was of these letters, 0 to 1. Engines that don't say are always believed."""
    values = [w.confidence for w in p.words or [] if letters(w.text)]
    return sum(values) / len(values) if values else 1.0


def is_certain(p) -> bool:
    """Whether one reading is enough to believe it."""
    return all(w.confidence >= CERTAIN for w in getattr(p, "words", None) or [] if letters(w.text))


@dataclass
class Place:
    box: tuple              # left, top, right, bottom, as parts of the picture
    text: str               # what this text says, as far as is known
    votes: Counter = field(default_factory=Counter)
    seen_at: float = 0.0
    read: int = 0
    last: str = ""
    in_a_row: int = 0
    missed: int = 0         # readings in a row without it
    disputed: bool = False  # the last reading said something else, but not often or certainly enough

    def add(self, text, weight, now):
        self.votes[text] += weight
        self.read, self.seen_at = self.read + 1, now
        self.in_a_row = self.in_a_row + 1 if text == self.last else 1
        self.last, self.missed = text, 0
        self.disputed = False
        if self.votes[self.text] <= min(1, self.votes[text]):  # read only once so far, so that one is no better than this one
            self.text = text
        best = max(self.votes, key=lambda t: (self.votes[t], t == self.text))
        if best != self.text and self.votes[best] >= 2 * self.votes[self.text] + 1 or self.in_a_row >= IN_A_ROW:
            self.text = best if self.in_a_row < IN_A_ROW else text
            if self.in_a_row == IN_A_ROW:
                self.votes = Counter({text: self.votes[text]})
        self.disputed = shape(self.text) != shape(text)

    @property
    def readable(self):
        return self.read < DOUBTFUL_AFTER or self.votes[self.text] >= 0.4 * sum(self.votes.values())


def _corners(box):
    return (box.center_x - box.width / 2, box.center_y - box.height / 2, box.center_x + box.width / 2, box.center_y + box.height / 2)


def _same_place(a, b) -> bool:
    shared = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    return shared >= 0.5 * max((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]), 1e-9)


class Readings:
    """Only used by the thread that reads the screen."""

    def __init__(self):
        self.places = []
        self.disputed = []  # boxes of the texts whose last reading was not believed

    def clear(self):
        self.places = []

    def settle(self, paragraphs, now, whole=True, changed=()) -> list:
        """The same paragraphs, each with the reading that its place had most often. Without the ones that can't be read
        reliably: there the original is better than a translation that keeps changing. `whole`: everything on the screen was read.
        `changed`: boxes in which the letters look different than before."""
        self.places = [p for p in self.places if now - p.seen_at < REMEMBER]
        result, by_height, seen = [], {}, set()
        for place in self.places:
            by_height.setdefault(int(place.box[1] * 20), []).append(place)
        for p in paragraphs:
            sure, count = certainty(p), len(letters(p.full_text))
            if sure < UNSURE_SHORT.get(count, UNSURE):
                continue
            box = _corners(p.box)
            row = int(box[1] * 20)
            place = next((k for r in (row, row - 1, row + 1) for k in by_height.get(r, ())
                          if _same_place(k.box, box) and any(alike(p.full_text, t) for t in (k.text, *k.votes))), None)
            # Enabled became Disabled, for example: the letters look different, and the OCR is certain of what it read. Of 980 labels
            # of a real game, 98% of the right readings were certain, and the only wrong ones among those lacked the end of a word
            other = place is not None and is_certain(p) and shape(p.full_text) != shape(place.text) and \
                any(_same_place(c, place.box) for c in changed)
            if place is not None and (other or place.missed >= AWAY and place.text != p.full_text):
                self.places = [k for k in self.places if k is not place]
                by_height[int(place.box[1] * 20)].remove(place)
                place = None
            if place is None:
                place = Place(box, p.full_text)
                self.places.append(place)
                by_height.setdefault(row, []).append(place)
            old = int(place.box[1] * 20)
            if old != row:
                by_height[old].remove(place)
                by_height.setdefault(row, []).append(place)
            place.box = box
            seen.add(id(place))
            place.add(p.full_text, 1.0 if is_certain(p) else 0.5, now)
            if place.readable:
                result.append(p if place.text == p.full_text else replace(p, full_text=place.text))
        self.disputed = [k.box for k in self.places if k.disputed and id(k) in seen]
        for place in self.places if whole else ():
            place.missed += id(place) not in seen
        return result
