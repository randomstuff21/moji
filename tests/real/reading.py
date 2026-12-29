"""Reads what somebody sees on the screen: the game's own texts, and the English that Moji put over them.

judge.py follows every picture and measures times. This part looks at the moments in which the screen stood still, reads the whole
picture like a person would, and says what is wrong with it. It never asks Moji what it meant to draw. What the game's texts are,
and what they mean, comes from the translations that belong to the game itself."""
import functools
import json
import re
from difflib import SequenceMatcher
from pathlib import Path

import cv2
import numpy as np

ASIAN = re.compile(r"[\u3041-\u30fa\u3400-\u9fff\uac00-\ud7af]")
GAME_TEXTS = Path.home() / "Documents" / "Moji test games" / "stk" / "data" / "po"


def compact(text):
    return re.sub(r"[\W_]+", "", text).lower()


# ---- the game's own translations ----

class Official:
    """What the game's texts say, and what they are in English."""

    def __init__(self, language, folder=GAME_TEXTS):
        self.english = {}       # the text without spaces and signs: [English, ...]
        self.forms = []         # (pattern, that text) for those in which the game fills in something, such as the name of a key
        entry, key = {}, None
        for line in (Path(folder) / f"{language}.po").read_text(encoding="utf-8").splitlines() + [""]:
            if m := re.match(r'(msgctxt|msgid|msgid_plural|msgstr(?:\[\d\])?) "(.*)"$', line):
                key = m[1]
                if key == "msgid" and "msgid" in entry:
                    self._add(entry)
                    entry = {}
                entry[key] = m[2]
            elif key and (m := re.match(r'"(.*)"$', line)):
                entry[key] += m[1]
            elif not line:
                self._add(entry)
                entry, key = {}, None
        self.texts = sorted(self.english, key=len)

    def _add(self, entry):
        for key, text in entry.items():
            if key.startswith("msgstr") and len(own := compact(_plain(text))):
                english = _plain(entry.get("msgid", ""))
                if english and english not in self.english.setdefault(own, []):
                    self.english[own].append(english)
                parts = [compact(p) for p in PLACES.split(text.replace("\\n", " "))]
                if len(parts) > 1 and len(own) >= 5:
                    self.forms.append((re.compile(".{0,9}".join(map(re.escape, parts)) + "$"), own))

    def filled_in(self, text):
        """The text of the game that this is, with something filled in."""
        return max((own for form, own in self.forms if form.match(text)), key=len, default=None)

    @functools.lru_cache(20000)
    def beginning(self, text):
        """(official text, how well this fits to its beginning, how much of it is here)"""
        best = None, 0.0, 0.0
        chars = set(text)
        for t in self.texts:
            if len(t) < 0.85 * len(text) or len(chars & set(t[:len(text) + 2])) < 0.7 * len(chars):
                continue
            fits = 1.0 if t.startswith(text) else SequenceMatcher(None, text, t[:len(text)], autojunk=False).ratio()
            if (round(fits, 2), -len(t)) > (round(best[1], 2), -len(best[0] or "")):
                best = t, fits, min(1.0, len(text) / len(t))
        return best

    @functools.lru_cache(20000)
    def two(self, text):
        """Where one label ends and the next one begins, if the reader took two that are close to each other for one. Else None."""
        whole, fits, share = self.beginning(text)
        if fits >= 0.85 or len(text) < 5:
            return None
        best = None
        for cut in range(2, len(text) - 1):
            a, b = self.beginning(text[:cut]), self.beginning(text[cut:])
            if min(a[1], b[1]) > 0.95 and min(a[2], b[2]) > 0.6 and max(a[2], b[2]) > 0.95:
                best = max(best or (0, 0), (a[2] + b[2], cut))
        return best and best[1]


PLACES = re.compile(r"%[\d$.]*[a-z]|\{\w*\}")


def _plain(text):
    return PLACES.sub(" ", text.replace("\\n", " ").replace('\\"', '"'))


# ---- reading a picture ----

class Word:
    __slots__ = "text", "rect"

    def __init__(self, text, rect):
        self.text, self.rect = text, rect


def _rect(b):
    return b.x, b.y, b.x + b.width, b.y + b.height


def around(rects):
    a, b, c, d = zip(*rects)
    return min(a), min(b), max(c), max(d)


def words_in(reader, picture):
    """Every line that the reader finds, in any language, as a list of words. Asian texts come letter by letter."""
    from PIL import Image
    answer = reader._read(Image.fromarray(cv2.cvtColor(np.ascontiguousarray(picture[..., :3]), cv2.COLOR_BGR2RGB)))
    lines = []
    for line in answer.lines if answer else []:
        if line.direction == 3 or abs(line.bounding_box.angle) > 8:
            continue
        found = []
        for w in line.words:
            parts = [Word(s.utf8_string, _rect(s.bounding_box)) for s in w.symbols] if ASIAN.search(w.utf8_string) else [Word(w.utf8_string, _rect(w.bounding_box))]
            found += [p for p in parts if p.text.strip()]
        if found:
            lines.append(found)
    return lines


class Block:
    """One text of the game: a label, or a sentence of several lines."""

    def __init__(self, lines, meaning=None, share=1.0):
        self.lines = lines                                  # of words
        self.rects = [around([w.rect for w in line]) for line in lines]
        self.rect = around(self.rects)
        self.text = "".join(w.text for line in lines for w in line)
        self.meaning, self.share = meaning, share           # the official text, and how much of it was read
        self.tall = float(np.median([r[3] - r[1] for r in self.rects]))


def blocks(lines, official):
    """The game's texts: labels that the reader took for one are separated, lines of one sentence are put together."""
    runs = []
    for line in lines:
        text = "".join(w.text for w in line)
        if not ASIAN.search(text):
            continue
        letters = [w for w in line for _ in compact(w.text)]
        whole = compact(text)
        cut = official.two(whole) if len(letters) == len(whole) else None
        for part in ([line] if cut is None else [line[:line.index(letters[cut])], line[line.index(letters[cut]):]]):
            if part:
                runs.append(part)
    runs.sort(key=lambda r: (around([w.rect for w in r])[1], around([w.rect for w in r])[0]))
    result, used = [], set()
    for i, run in enumerate(runs):
        if i in used:
            continue
        used.add(i)
        own, text = [run], compact("".join(w.text for w in run))
        meaning, fits, share = official.beginning(text)
        while meaning and fits > 0.75 and share < 0.97:
            last = around([w.rect for w in own[-1]])
            tall = last[3] - last[1]
            best = None
            for k, other in enumerate(runs):
                r = around([w.rect for w in other])
                below = -0.3 * tall < r[1] - last[3] < 1.2 * tall and min(r[2], last[2]) > max(r[0], last[0])
                beside = abs(r[1] - last[1]) < 0.4 * tall and 0 <= r[0] - last[2] < 1.2 * tall
                if k in used or not (below or beside):
                    continue
                m, f, s = official.beginning(text + compact("".join(w.text for w in other)))
                if m and f >= min(fits, 0.85) - 0.03 and s > share and (best is None or f > best[1]):
                    best = k, f, m, s
            if best is None:
                break
            k, fits, meaning, share = best
            used.add(k)
            own.append(runs[k])
            text += compact("".join(w.text for w in runs[k]))
        if fits <= 0.75:
            meaning, share = official.filled_in(text), 1.0
        result.append(Block(own, meaning, share))
    return result


class Label:
    """Words that stand together on the finished picture."""

    def __init__(self, words):
        self.words, self.rect = words, around([w.rect for w in words])
        self.text = " ".join(w.text for w in words)


def labels(lines, texts=()):
    """The lines of the finished picture, cut where the space is too wide for one between words, or wide and between two of the `texts`."""
    def under(word):
        x, y = (word.rect[0] + word.rect[2]) / 2, (word.rect[1] + word.rect[3]) / 2
        return next((b for b in texts if b.rect[0] - 0.3 * b.tall < x < b.rect[2] + 0.3 * b.tall and b.rect[1] - 0.3 * b.tall < y < b.rect[3] + 0.3 * b.tall), None)
    result = []
    for line in lines:
        now, tall = [], max([w.rect[3] - w.rect[1] for w in line], default=1)  # "a" is much lower than its line
        for w in line:
            space = (w.rect[0] - now[-1].rect[2]) / tall if now else 0
            if space > 1.1 or space > 0.55 and under(w) is not under(now[-1]) and under(w):
                result.append(Label(now))
                now = []
            now.append(w)
        result.append(Label(now))
    return result


def mixed(game, drawn):
    """What can be seen: the game with the translations on top."""
    if drawn is None:
        return game[..., :3]
    rest = cv2.cvtColor(255 - drawn[..., 3], cv2.COLOR_GRAY2BGR)
    return cv2.add(np.ascontiguousarray(drawn[..., :3]), cv2.multiply(np.ascontiguousarray(game[..., :3]), rest, scale=1 / 255))


# ---- exactly where letters are ----

def _behind(part, tall):
    """What is behind the letters: what most of the pixels around show. Half the size is exact enough for that, and much quicker."""
    size, half = min(round(0.75 * tall) | 1, 255), cv2.resize(np.ascontiguousarray(part), None, fx=0.5, fy=0.5, interpolation=cv2.INTER_NEAREST)
    half = cv2.medianBlur(cv2.copyMakeBorder(half, *[size] * 4, cv2.BORDER_REPLICATE), size)[size:-size, size:-size]
    return cv2.resize(half, part.shape[1::-1], interpolation=cv2.INTER_LINEAR)


def contrast(picture, rect, space):
    """(how much each pixel differs from what is around it, left, top of this part)"""
    x, y = max(0, round(rect[0] - space)), max(0, round(rect[1] - space))
    part = picture[y:round(rect[3] + space), x:round(rect[2] + space), :3]
    if min(part.shape[:2]) < 4:
        return np.zeros(part.shape[:2], np.int16), x, y
    behind = _behind(part, rect[3] - rect[1])
    return np.abs(part.astype(np.int16) - behind).max(axis=2), x, y


def _strokes(picture, x, y, shape, tall):
    """How much darker, and how much lighter, each pixel is than what is on both sides of it. That finds strokes, but not the edge between
    two areas behind the letters."""
    gray = cv2.cvtColor(np.ascontiguousarray(picture[y:y + shape[0], x:x + shape[1], :3]), cv2.COLOR_BGR2GRAY)
    k = np.ones((max(5, round(0.45 * tall)) | 1,) * 2, np.uint8)
    space = k.shape[0]
    wide = cv2.copyMakeBorder(gray, *[space] * 4, cv2.BORDER_REPLICATE)
    return tuple(cv2.morphologyEx(wide, way, k)[space:-space, space:-space].astype(np.int16) for way in (cv2.MORPH_BLACKHAT, cv2.MORPH_TOPHAT))


def exact(picture, rect):
    """(the box of the letters, whether that is sure). The reader's boxes are up to 5 pixels off. So the letters are looked for by how
    much they stand out, in several ways. For each side, the way that fits best to what the reader saw is the right one."""
    tall = rect[3] - rect[1]
    differs, x, y = contrast(picture, rect, 0.4 * tall + 2)
    if min(differs.shape) < 4:
        return rect, False
    dark, light = _strokes(picture, x, y, differs.shape, tall)
    inside = np.s_[max(0, round(rect[1]) - y):round(rect[3]) - y, max(0, round(rect[0]) - x):round(rect[2]) - x]
    part = picture[y:y + differs.shape[0], x:x + differs.shape[1], :3].astype(np.int16)
    color = part.max(axis=2) - part.min(axis=2)
    # The game's titles are orange with a dark outline, which can't be seen on something dark. So those are measured by their color
    title = np.percentile(color[inside], 88) > 120 > 60 > np.percentile(color[inside], 25) if color[inside].size else False
    found = []
    for source in (color,) if title else (dark, light, np.maximum(dark, light), differs):
        if not source[inside].size:
            continue
        level = np.percentile(source[inside], 96)
        if level < 16:
            continue
        for share in (0.5, 0.4, 0.6, 0.3):
            mask = (source > share * level).astype(np.uint8)
            count, pieces, sizes, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
            a, b, w, h, n = sizes.T
            # Borders and shapes behind the letters reach out of this part, or lie completely beside the reader's box
            edge = (a <= 0) & (w > tall) | (a + w >= mask.shape[1]) & (w > tall) | (h > 1.45 * tall) | (n < 3) | (w > 2.2 * tall) & (h < 0.35 * tall)
            away = (a >= rect[2] - x + 0.12 * tall) | (a + w <= rect[0] - x - 0.12 * tall) | (b >= rect[3] - y) | (b + h <= rect[1] - y)
            keep = ~edge & ~away
            keep[0] = False
            if not keep.any():
                continue
            found.append((x + a[keep].min(), y + b[keep].min(), x + (a + w)[keep].max(), y + (b + h)[keep].max()))
    box, sure = list(rect), True
    for side in range(4):
        nearest = min((f[side] for f in found), key=lambda v: (round(abs(v - rect[side])), v if side < 2 else -v), default=None)
        if nearest is not None and abs(nearest - rect[side]) <= 3 + 0.15 * tall:
            box[side] = nearest
        elif side in (0, 2):  # these letters touch something else: the reader's own box is all there is
            sure = False
    # The last letter may run on into a shape behind it. Then nobody knows where it ends
    ink = np.maximum(dark, light) > max(0.3 * np.percentile(np.maximum(dark, light)[inside], 96), 14) if not title else None
    for side, way in ((0, -1), (2, 1)):
        if ink is None:
            break
        a, b = max(0, box[1] - y), box[3] - y
        column = box[side] - x - (side == 2)
        now, went = ink[a:b, column] if 0 <= column < ink.shape[1] else np.zeros(1, bool), 0
        while 0 <= column + way < ink.shape[1] and now.any() and went < 4:
            column += way
            now, went = ink[a:b, column] & (cv2.dilate(now.astype(np.uint8), np.ones((3, 1), np.uint8))[:, 0] > 0), went + 1
        if went >= 4:
            sure = False
    return tuple(int(v) for v in box), sure


def exact_in(pictures, rect):
    """The same from several pictures: what moves behind the letters is somewhere else in each, the letters are not."""
    boxes, sure = zip(*(exact(p, rect) for p in pictures))
    boxes = np.array(boxes)
    box = np.median(boxes, axis=0)
    agree = (np.abs(boxes - box)[:, [0, 2]].max(axis=1) <= 2).mean()
    return tuple(int(v) for v in box), bool(np.mean(sure) >= 0.5 and agree >= 0.5)


def style_of(picture, rect):
    """How much of the letters is dark, light and colored, compared with what is behind them. Their outline counts too."""
    differs, x, y = contrast(picture, rect, 2)
    if min(differs.shape) < 4:
        return None
    dark, light = _strokes(picture, x, y, differs.shape, rect[3] - rect[1])
    part = np.ascontiguousarray(picture[y:y + differs.shape[0], x:x + differs.shape[1], :3])
    gray = cv2.cvtColor(part, cv2.COLOR_BGR2GRAY)
    # The space between two dark strokes is no light stroke: it is only as light as everything around
    away = gray.astype(np.int16) - _behind(gray, rect[3] - rect[1])
    dark, light = (dark > 16) & (away < -16), (light > 16) & (away > 16)
    ink = dark | light
    if ink.sum() < 12:
        return None
    part = cv2.blur(part, (3, 1))[ink].astype(np.int16)  # Windows draws thin letters with colored edges that nobody sees as a color
    return dict(dark=float(dark[ink].mean()), light=float(light[ink].mean()), colored=float((part.max(axis=1) - part.min(axis=1) > 120).mean()))


def anchors(block, others, game=None):
    """At which side a text is lined up with its neighbours: {"left"}, {"middle"}, {"right"}, or all if that can't be known."""
    def edges(b):  # the reader's own box is a few pixels off, which is as much as the difference between two sides
        if game is not None and getattr(b, "exactly", None) is None and len(b.rects) == 1:
            b.exactly = exact(game, b.rect)[0]
        return getattr(b, "exactly", None) or b.rect
    r, tall = edges(block), block.tall
    if len(block.rects) > 1:
        lefts, middles = np.ptp([q[0] for q in block.rects]), np.ptp([(q[0] + q[2]) / 2 for q in block.rects])
        if min(lefts, middles) < 0.4 * tall and max(lefts, middles) > 0.8 * tall:
            return {"left"} if lefts < middles else {"middle"}
    votes, support = {"left": 0, "middle": 0, "right": 0}, {"left": 0, "middle": 0, "right": 0}
    for o in others:
        if o is block or min(o.rect[2], r[2]) <= max(o.rect[0], r[0]) or abs(o.tall - tall) > 0.35 * tall:
            continue
        q = edges(o)
        off = dict(left=abs(q[0] - r[0]), middle=abs(q[0] + q[2] - r[0] - r[2]) / 2, right=abs(q[2] - r[2]))
        for side in off:
            support[side] += off[side] < 0.2 * tall
        side, second, _ = sorted(off, key=off.get)
        if off[side] < 0.2 * tall and off[second] > (0.5 if game is None else 0.35) * tall:
            votes[side] += 1
    first, second, _ = sorted(votes.values(), reverse=True)
    side = max(votes, key=votes.get)
    if first > 2 * second and support[side] > 1:
        return {side}
    # Labels in one row, such as those below icons: which of their sides are the same distance from each other?
    row = sorted((o.rects[0] for o in others if abs(o.rects[0][1] + o.rects[0][3] - block.rects[0][1] - block.rects[0][3]) < 0.5 * tall and
                  abs(o.tall - tall) < 0.35 * tall))
    if len(row) >= 4:
        lefts = np.diff([q[0] for q in row])
        middles = np.diff([(q[0] + q[2]) / 2 for q in row])
        if middles.std() < 0.35 * lefts.std():
            return {"middle"}
    return {"left", "middle", "right"}


# ---- what is wrong in one picture ----

class Seen:
    """One text of the game, and what somebody sees in its place."""

    def __init__(self, block, covered):
        self.block, self.covered, self.labels, self.wrong = block, covered, [], []
        self.english = ""


def _overlap(a, b):
    return max(0, min(a[2], b[2]) - max(a[0], b[0])), max(0, min(a[3], b[3]) - max(a[1], b[1]))


def _share(alpha, rect):
    part = alpha[max(0, round(rect[1])):round(rect[3]), max(0, round(rect[0])):round(rect[2])]
    return float((part > 100).mean()) if part.size else 0.0


def _was_missed(reader, game, rect):
    """Whether there is a text of the game in this place that the reader didn't see at first. Alone and larger, it does."""
    tall = rect[3] - rect[1]
    x0, y0, x1, y1 = max(0, rect[0] - 2 * tall), max(0, rect[1] - tall), rect[2] + 2 * tall, rect[3] + tall
    part = cv2.resize(np.ascontiguousarray(game[y0:y1, x0:x1, :3]), None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    return any(ASIAN.search(w.text) for line in words_in(reader, part) for w in line)


def look(reader, official, game, drawn, known=None, earlier=(), meanings=None):
    """[Seen, ...]: every text of the game with everything that is wrong about its translation, as (kind, detail). `earlier`: other
    pictures of the game with the same texts and translations."""
    found = known if known is not None else blocks(words_in(reader, game), official)
    if drawn is None:
        return [Seen(b, 0.0) for b in found]
    alpha, whole = drawn[..., 3], mixed(game, drawn)
    wholes = [whole, *(mixed(g, drawn) for g in earlier)]
    seen = [Seen(b, _share(alpha, b.rect)) for b in found]
    lines = words_in(reader, whole)
    english = [n for n in labels([[w for w in line if not ASIAN.search(w.text)] for line in lines if any(not ASIAN.search(w.text) for w in line)], found)
               if _share(alpha, n.rect) > 0.5 and compact(n.text)]
    stray = []
    for n in english:
        best = None
        for s in seen:
            r, extra = s.block.rect, 0.5 * s.block.tall
            wide, high = _overlap((r[0] - extra, r[1] - extra, r[2] + extra, r[3] + extra), n.rect)
            if wide and high > 0.3 * (n.rect[3] - n.rect[1]) and (best is None or wide * high > best[0]):
                best = wide * high, s
        if best:
            best[1].labels.append(n)
        elif len(compact(n.text)) > 2 and not _was_missed(reader, game, n.rect):
            stray.append(Seen(Block([n.words]), 1.0))
            stray[-1].wrong.append(("words without a text", n.text))
    for n in english:  # one translation in the middle of two labels
        both = [s for s in seen if s.covered > 0.5 and _overlap(s.block.rects[0], n.rect)[0] > 0.2 * (n.rect[2] - n.rect[0]) and
                _overlap(s.block.rects[0], n.rect)[1] > 0.4 * s.block.tall]
        alone = [s for s in both if not any(m is not n and _overlap(s.block.rects[0], m.rect)[1] > 0.4 * s.block.tall for m in s.labels)]
        if len(both) == len(alone) == 2:
            for s in both:
                s.wrong.append(("two labels as one", n.text))
    for s in seen:
        b = s.block
        s.labels.sort(key=lambda n: (round(n.rect[1] / b.tall), n.rect[0]))
        s.english = " ".join(n.text for n in s.labels)
        if not s.labels and s.covered > 0.5 and not s.wrong:
            beside = next((n for n in english if _overlap(n.rect, b.rect)[0] > 0.12 * (b.rect[2] - b.rect[0]) and _overlap(n.rect, b.rect)[1] > 0.4 * b.tall), None)
            if beside:
                s.wrong.append(("two labels as one", beside.text))
            elif _letters_drawn(drawn, b.rect) < 15:
                s.wrong.append(("empty cover", ""))
            else:
                s.wrong.append(("cannot be read", ""))
        if s.covered > 0.5 or s.labels:
            if left := _left_over(game, alpha, b):
                s.wrong.append(("letters left over", left))
        if s.labels:
            if not s.wrong or s.wrong[0][0] != "two labels as one":
                _check_place(s, found, [game, *earlier], wholes)
            if meanings and not any(k == "two labels as one" for k, _ in s.wrong):
                grade, why = meanings.grade(b.meaning or compact(b.text), s.english)
                if grade != "right":
                    means = (official.english.get(b.meaning) or ["?"])[0]
                    s.wrong.append(({"wrong": "wrong translation", "poor": "poor wording", "unknown": "unknown translation"}[grade], f"{s.english} for {means}. {why}"))
            _check_color(s, game, whole)
            _check_cover(s, game, drawn, whole)
            for o in seen:
                if o is not s:
                    for n, m in ((n, m) for n in s.labels for m in (o.labels or ([o.block] if o.covered < 0.5 else []))):
                        wide, high = _overlap(n.rect, m.rect)
                        if wide > 6 and high > 0.35 * min(n.rect[3] - n.rect[1], m.rect[3] - m.rect[1]):
                            s.wrong.append(("over other text", f"{n.text} / {m.text}"))
    return seen + stray


def _letters_drawn(drawn, rect):
    part = np.ascontiguousarray(drawn[max(0, round(rect[1])):round(rect[3]), max(0, round(rect[0])):round(rect[2])])
    differs, _, _ = contrast(part, (0, 0, part.shape[1], part.shape[0]), 0)
    return int(((differs > 45) & (part[..., 3] > 150)).sum())


def _left_over(game, alpha, block):
    """Pieces of the original that can still be seen beside its translation."""
    pieces = 0
    for i, r in enumerate(block.rects):
        missing = 0
        if block.share < 0.98 and block.meaning and i == len(block.rects) - 1 and len(compact(block.text)) < 12:  # the reader didn't see the last letters
            own = len(compact(block.text))
            missing = (len(block.meaning) - own) * (block.rect[2] - block.rect[0]) / own + 0.3 * block.tall
        rect = r[0], r[1], r[2] + missing, r[3]
        differs, x, y = contrast(game, rect, 0)
        if not differs.size:
            continue
        ink = differs > max(0.55 * np.percentile(differs, 96), 40)
        bare = alpha[y:y + ink.shape[0], x:x + ink.shape[1]] < 90
        count, _, sizes, _ = cv2.connectedComponentsWithStats((ink & bare).astype(np.uint8), connectivity=8)
        pieces += sum(int(n) for *_, n in sizes[1:] if n >= 4)
    return f"{pieces} pixels" if pieces >= 10 else ""


def _check_place(s, found, games, wholes):
    b = s.block
    own, theirs = [exact_in(games, r) for r in b.rects], [exact_in(wholes, n.rect) for n in s.labels]
    a, c = around([r for r, _ in own]), around([r for r, _ in theirs])
    sure = all(v for _, v in own + theirs)
    if b.share < 0.9 and len(compact(b.text)) < 12:
        sure = False  # the reader missed a part of the label
    sides = anchors(b, found, games[0])
    off = dict(left=abs(c[0] - a[0]), middle=abs(c[0] + c[2] - a[0] - a[2]) / 2, right=abs(c[2] - a[2]))
    across = min(off[k] for k in sides)
    middle, quarter = (a[1] + a[3]) / 2, (theirs[0][0][3] - theirs[0][0][1]) / 4
    down = max(c[1] + quarter - middle, middle - c[3] + quarter, 0)
    s.place = a, c, sides, across, down, sure
    if max(across, down) > (3 if sure else 8):
        s.wrong.append(("away from its text", f"{across:.0f} across, {down:.0f} down ({'/'.join(sorted(sides))}). Text {tuple(map(int, a))}, translation {c}"))
    elif max(across, down) > 3:
        s.wrong.append(("place not sure", f"{across:.0f} across, {down:.0f} down. Text {tuple(map(int, a))}, translation {c}"))


def _check_color(s, game, whole):
    """Letters of another kind: light instead of dark, or with an outline or a color that the game's letters don't have, or the reverse."""
    r, n = s.block.rects[0], s.labels[0].rect
    if min(r[2], n[2]) - max(r[0], n[0]) > s.block.tall:  # an icon beside the original isn't a part of its translation
        n = max(r[0], n[0]), n[1], min(r[2], n[2]), n[3]
    a, c = style_of(game, r), style_of(whole, n)
    if a is None or c is None:
        return
    s.styles = a, c
    for kind in ("light", "dark", "colored"):
        if a[kind] < 0.12 and c[kind] > 0.3 or kind == "colored" and a[kind] > 0.3 and c[kind] < 0.08:
            s.wrong.append(("another color", f"{kind}: {a[kind]:.2f} became {c[kind]:.2f}"))


def _check_cover(s, game, drawn, whole):
    """A cover has to look like what is behind the original. A patch of another color can be seen."""
    b = s.block
    for r in b.rects:
        grow = round(0.15 * b.tall)
        x0, y0, x1, y1 = max(0, round(r[0]) - grow), max(0, round(r[1]) - grow), round(r[2]) + grow, round(r[3]) + grow
        cover = drawn[y0:y1, x0:x1, 3] > 235
        ink = np.zeros(cover.shape, bool)
        for picture in (game, whole):  # neither where the original's letters are, nor the translation's
            differs, x, y = contrast(picture, (x0, y0, x1, y1), 0)
            dark, light = _strokes(picture, x, y, differs.shape, b.tall)
            strong = np.maximum(dark, light)
            ink |= cv2.dilate((strong > max(12, 0.15 * np.percentile(strong, 97))).astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
        free = cover & ~ink
        if free.sum() < 0.1 * cover.size:
            continue
        off = np.abs(game[y0:y1, x0:x1, :3].astype(np.int16) - whole[y0:y1, x0:x1])[free].max(axis=1)
        s.cover = max(getattr(s, "cover", 0), float((off > 20).mean()))
    if getattr(s, "cover", 0) > 0.5:
        s.wrong.append(("the cover can be seen", f"{100 * s.cover:.0f}% of it has another color"))


# ---- what it means ----

LOOK_ALIKE = str.maketrans("\u0430\u0435\u043e\u0440\u0441\u0445\u0443\u0456\u043a\u043c\u0442", "aeopcxyikmt")  # Russian letters. The reader mixes them up


def simple(english):
    return re.sub(r"[^a-z0-9]+", " ", english.lower().translate(LOOK_ALIKE)).strip()


def _similar(a, b):
    a, b = a.replace(" ", ""), b.replace(" ", "")
    if min(len(a), len(b)) > 25:  # long texts are cut off in the game, not always at the same place
        n = min(len(a), len(b))
        a, b = a[:n], b[:n]
    return SequenceMatcher(None, a, b, autojunk=False).ratio()


class Meanings:
    """Whether a translation is right. meanings.json has those that somebody has looked at. For all others, the game's own English
    decides if it can. If not, the answer is "unknown", and somebody has to look."""

    def __init__(self, language, official, file=Path(__file__).with_name("meanings.json")):
        self.graded, self.official = json.loads(Path(file).read_text(encoding="utf-8")).get(language, {}), official

    @functools.lru_cache(20000)
    def grade(self, meaning, english):
        """("right" | "poor" | "wrong" | "unknown", why)"""
        shown = simple(english)
        own = self.graded.get(meaning, {})
        best = max(((_similar(shown, simple(e)), grade) for grade, found in own.items() for e in found), default=(0, ""))
        if best[0] > 0.93:
            return best[1], ""
        words, theirs = set(shown.split()), [set(simple(e).split()) for e in self.official.english.get(meaning, [])]
        if any(len(words & t) >= 0.6 * max(len(words), len(t)) for t in theirs):
            return "right", ""
        for other, grades in self.graded.items():  # what another text of the game means
            if other != meaning and any(_similar(shown, simple(e)) > 0.93 for e in grades.get("right", []) + self.official.english.get(other, [])):
                return "wrong", f"that is {self.official.english.get(other, [other])[0]}"
        return "unknown", ""


# ---- when to look ----

STANDS = 0.2            # seconds in which the translations stayed as they are: long enough to see what is wrong with them


def pick(frames, times):
    """The picture that was there at each of these times, without going through all the others."""
    from tests.real.recorder import pictures
    starts, result = [t for t, _ in frames], []
    for t in times:
        last = first = max(int(np.searchsorted(starts, t, "right")) - 1, 0)
        while first and not (frames[first][1] and frames[first][1][0] == "whole"):
            first -= 1
        for _, picture in pictures(frames[first:last + 1]):
            pass
        result.append(picture)
    return result


def moments(seen, steps, end):
    """Times in which the translations stood still, and those right before the player did something. `seen`: [(time, translations)]"""
    found, times = set(), [t for t, _ in seen] + [end]
    for (a, drawn), b in zip(seen, times[1:]):
        if drawn is not None and b - a >= STANDS:
            found.add(round(b - 0.03, 3))
            found.update(round(a + 1.5 * i, 3) for i in range(1, int((b - a) / 1.5)))
    for t, _ in steps[1:]:
        k = int(np.searchsorted(times, t - 0.05, "right")) - 1
        if k >= 0 and t - 0.05 - times[k] >= STANDS and seen[min(k, len(seen) - 1)][1] is not None:
            found.add(round(t - 0.05, 3))
    kept = []
    for t in sorted(found):
        if not kept or t - kept[-1] > 0.1:
            kept.append(t)
    return kept


def look_at_all(reader, official, game, seen, steps, meanings=None):
    """[(time, [Seen, ...])] for every such moment."""
    result, times, before = [], [t for t, _ in seen], None
    for t in moments(seen, steps, steps[-1][0]):
        k = int(np.searchsorted(times, t, "right")) - 1
        since = max([times[k]] + [s for s, _ in steps if s < t])
        earlier = [e for e in (t - 0.25, t - 0.6) if e > since + 0.05]
        now, *others = pick(game, [t, t - 0.15, *earlier])
        if others[0].shape != now.shape:
            continue
        if before is None or before[0].shape != now.shape or not _still(before[0], now, 0.002):
            before = now, blocks(words_in(reader, now), official)
        if not _same_texts(others[0], now, before[1]):
            t, now = t - 0.15, others[0]  # the page has just changed, and judge.py measures how quickly the translations go
            before = now, blocks(words_in(reader, now), official)
            if t < since + STANDS or not _same_texts(pick(game, [t - 0.15])[0], now, before[1]):
                continue
        result.append((t, look(reader, official, now, seen[k][1], known=before[1], meanings=meanings,
                                earlier=[p for p in others[1:] if p.shape == now.shape and _still(p, now)])))
    return result


def _same_texts(a, b, texts):
    """Whether these texts stand in the same places in both pictures, whatever moves behind them."""
    if a.shape != b.shape or not texts:
        return False
    same = 0
    for block in texts:
        x0, y0, x1, y1 = (max(0, round(v)) for v in block.rect)
        p, q = (cv2.cvtColor(np.ascontiguousarray(i[y0:y1, x0:x1, :3]), cv2.COLOR_BGR2GRAY).astype(np.float32) for i in (a, b))
        p, q = p - cv2.blur(p, (31, 31)), q - cv2.blur(q, (31, 31))
        same += float((p * q).sum()) > 0.75 * float(np.sqrt((p * p).sum() * (q * q).sum()))
    return same >= 0.8 * len(texts)


def _still(a, b, most=0.1):
    """The same page: most of it is the same, though something may move in it."""
    small = [cv2.resize(p[..., :3], None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA).astype(np.int16) for p in (a, b)]
    return (np.abs(small[0] - small[1]).max(axis=2) > (40 if most > 0.05 else 25)).mean() < most
