"""Checks every picture of a recorded round against the finish line in docs/V0.3-PLAN.md.

    venv/Scripts/python -m tests.real.judge dist/real/zh_CN-1 [more rounds]

What could really be read comes from the game's own window, which was recorded without Moji's translations: each text is found
with the text reader on pictures that stand still, and then followed through every picture. What Moji drew comes from a recording
of its overlay, and whether something lies on another window from a recording of the whole screen."""
import json
import re
import sys
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

import tests  # keeps away from the user's settings

import cv2
import numpy as np

from tests.real import reading
from tests.real.recorder import load, pictures

cv2.setNumThreads(2)
LETTERS = r"[\u3041-\u30fa\u3400-\u9fff\uac00-\ud7af]"
GONE_WITHIN = 0.15      # seconds, for the translations of an old page
AWAY = 3                # pixels
ANIMATION = 0.35        # seconds in which Windows itself draws a window smaller or see-through while it opens or closes
LATE = 0.03             # the recording of a window that comes up again starts with what it showed before. The screen doesn't
FADES_IN = 0.2          # seconds that a new translation may take to fade in. It can be read from its first picture on
SETTLED = 0.06          # seconds without another picture, then it has faded in. Next to a busy game two of them can be 0.04 apart
FRAME = 0.034           # the recordings of two windows can be two pictures apart


class Line:
    """One text in one place, for as long as it is there."""

    def __init__(self, text, rect, picture, fancy, number):
        self.text, self.rect, self.fancy, self.number = text, rect, fancy, number
        self.look = _gray(_cut(picture, rect))
        self.ink = _with_missed_ones(picture, _ink(picture, rect, fancy), fancy)
        self.lives = []     # [start, end]


def _cut(picture, r):
    return picture[max(r[1], 0):r[3], max(r[0], 0):r[2]]


def _gray(part):
    return cv2.cvtColor(part, cv2.COLOR_BGRA2GRAY).astype(np.float32)


def _alike(a, b):
    """How much two gray pictures show the same letters, up to 1, whatever the brightness behind them is."""
    if a.shape != b.shape or not a.size:
        return 0.0
    a, b = a - cv2.blur(a, (31, 31)), b - cv2.blur(b, (31, 31))
    size = float(np.sqrt((a * a).sum() * (b * b).sum()))
    return float((a * b).sum() / size) if size > 1 else 0.0


def _thin_lines(gray):
    k = max(5, gray.shape[0] // 4 | 1)
    return np.maximum(cv2.morphologyEx(gray, cv2.MORPH_TOPHAT, np.ones((k, k))), cv2.morphologyEx(gray, cv2.MORPH_BLACKHAT, np.ones((k, k))))


def _colored(part):
    part = part[..., :3].astype(np.int16)
    return (part.max(axis=-1) - part.min(axis=-1) > 110) & (part.max(axis=-1) > 180)


def _ink(picture, rect, fancy=False):
    """The exact box of the letters."""
    k = max(5, (rect[3] - rect[1]) // 4 | 1)  # thin strokes, and not the edges of what is behind the letters
    x, y = max(rect[0] - 2 * k, 0), max(rect[1] - 2 * k, 0)  # with some space around: a narrow strip of background isn't a stroke
    gray = _gray(_cut(picture, (x, y, rect[2] + 2 * k, rect[3] + 2 * k)))
    thin = np.maximum(cv2.morphologyEx(gray, cv2.MORPH_TOPHAT, np.ones((k, k))), cv2.morphologyEx(gray, cv2.MORPH_BLACKHAT, np.ones((k, k))))
    if fancy:  # only what has the color of the titles: over a moving picture there are strokes everywhere
        color = _colored(_cut(picture, (x, y, rect[2] + 2 * k, rect[3] + 2 * k))).astype(np.uint8)
        thin = thin * cv2.morphologyEx(color, cv2.MORPH_TOPHAT, np.ones((k, k), np.uint8))
    else:  # the edge of a light shape behind dark letters isn't a part of them, however sharp it is
        area = np.s_[rect[1] - y:rect[3] - y, rect[0] - x:rect[2] - x]
        own = thin[area] > 0.6 * np.percentile(thin[area], 97)
        if own.sum() > 20 and (~own).sum() > 20:
            level, behind = float(np.median(gray[area][own])), float(np.median(gray[area][~own]))
            if abs(level - behind) > 30:
                thin = thin * ((gray - behind) / (level - behind) > 0.35)
    beside = thin[rect[1] - y:rect[3] - y]
    thin = beside[:, rect[0] - x:rect[2] - x]
    away = thin > max(0.22 * np.percentile(thin, 97), 12)  # dark letters may lie partly on something dark
    rows, columns = np.flatnonzero(away.sum(1) > 0), np.flatnonzero(away.sum(0) > 0)
    if not len(rows) or not len(columns):
        return rect
    left, right = rect[0] - x + int(columns[0]), rect[0] - x + int(columns[-1]) + 1
    strokes = (beside > max(0.22 * np.percentile(thin, 97), 12)).any(axis=0)
    if right == rect[2] - x:  # the OCR's box may end within the last letter. A longer line is the border of a button
        more = next((i for i, on in enumerate(strokes[right:right + k + 1]) if not on), k + 1)
        right += more if more <= k else 0
    if left == rect[0] - x:
        more = next((i for i, on in enumerate(strokes[:left][::-1][:k + 1]) if not on), k + 1)
        left -= more if more <= k else 0
    return x + left, rect[1] + int(rows[0]), x + right, rect[1] + int(rows[-1]) + 1


def _with_missed_ones(picture, ink, fancy=False):
    """The OCR sometimes leaves out the last character of a label. What stands right beside it, as high as it and no higher, belongs to it."""
    tall = ink[3] - ink[1]
    k, wide = max(5, tall // 4 | 1), round(1.4 * tall)
    x, y = max(ink[0] - wide, 0), max(ink[1] - k - 4, 0)
    gray = _gray(_cut(picture, (x, y, ink[2] + wide, ink[3] + k + 4)))
    thin = np.maximum(cv2.morphologyEx(gray, cv2.MORPH_TOPHAT, np.ones((k, k))), cv2.morphologyEx(gray, cv2.MORPH_BLACKHAT, np.ones((k, k))))
    own = thin[ink[1] - y:ink[3] - y, ink[0] - x:ink[2] - x]
    if not own.size or tall < 12:
        return ink
    level = np.median(gray[ink[1] - y:ink[3] - y, ink[0] - x:ink[2] - x][own > np.percentile(own, 90)])  # how dark the letters are
    strokes = (thin > max(0.4 * np.percentile(own, 97), 25)) & (np.abs(gray - level) < 40)
    if fancy:  # by the color of the titles. There is a wide space before their exclamation marks
        color = _colored(_cut(picture, (x, y, ink[2] + wide, ink[3] + k + 4))).astype(np.uint8)
        strokes = cv2.morphologyEx(color, cv2.MORPH_TOPHAT, np.ones((k, k), np.uint8)) > 0
    space = (0.75 if fancy else 0.3) * tall
    _, _, pieces, _ = cv2.connectedComponentsWithStats(strokes.astype(np.uint8), connectivity=8)
    pieces = [(x + a, y + b, x + a + w, y + b + h) for a, b, w, h, n in pieces[1:] if n >= 6]
    characters = []  # many consist of pieces above each other
    for a, b, c, d in sorted(pieces):
        if characters and a < characters[-1][2] and c - characters[-1][0] <= 1.2 * tall:
            q = characters[-1]
            characters[-1] = q[0], min(q[1], b), max(q[2], c), max(q[3], d)
        else:
            characters.append((a, b, c, d))
    left, right = ink[0], ink[2]
    for _ in range(3):
        for a, b, c, d in characters:
            if b < ink[1] - 2 or d > ink[3] + 2 or c - a > 1.2 * tall or d - b < 0.4 * tall or c >= x + thin.shape[1] - 1 or a <= x:
                continue
            if right - 1 <= a <= right + space:
                right = c
            elif left - space <= c <= left + 1:
                left = a
    return left, ink[1], right, ink[3]


def _shared(a, b):
    return max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))


def _area(a):
    return max(1, (a[2] - a[0]) * (a[3] - a[1]))


def letters(text):
    return re.sub(r"[\W_]+", "", text)


# ---- what could be read ----

def _reader(language="zh_CN"):
    from meikipop.config.config import config
    config.translate_enabled, config.translate_source_lang = True, {"zh_CN": "zh", "en": "auto"}.get(language, language)
    from meikipop.ocr.providers.screenai.provider import ScreenAiOcr
    return ScreenAiOcr()


def read(reader, picture):
    """(text, rect, fancy) of every line."""
    from PIL import Image
    from meikipop.translate import look
    height, width = picture.shape[:2]
    found = []
    for p in reader.scan(Image.fromarray(cv2.cvtColor(picture, cv2.COLOR_BGRA2RGB))) or []:
        if not re.search(LETTERS, p.full_text):
            continue
        lines, size, vertical = look.text_lines(p, width, height)
        text = "".join(p.full_text.split())
        for i, r in enumerate(lines):
            rect = tuple(int(round(v)) for v in (r[0] - 2, r[1] - 2, r[2] + 2, r[3] + 2))
            rect = max(rect[0], 0), max(rect[1], 0), min(rect[2], width), min(rect[3], height)
            if rect[2] - rect[0] < 8 or rect[3] - rect[1] < 8:
                continue
            colors = _colored(_cut(picture, rect))
            part = _cut(picture, rect).reshape(-1, 4)[:, :3].astype(int)
            rest = part[~colors.reshape(-1)]  # large letters cover more than what is behind them
            behind = np.median(rest, axis=0) if len(rest) else np.array([0, 0, 255])
            # The game's titles: orange letters with a dark edge, over a picture
            colored = colors.mean() > 0.12 and behind.max() - behind.min() < 60
            found.append((f"{text}#{i}" if len(lines) > 1 else text, rect, bool(colored)))
    return found


def find_lines(frames, reader):
    """Every text that was ever there, with the times. Reads each different picture that stood still."""
    still, last_change, before, stands = [], None, None, None
    for t, picture in pictures(frames):
        small = cv2.resize(picture[..., :3], None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA).astype(np.int16)
        if before is None or before.shape != small.shape or (np.abs(small - before).max(axis=2) > 25).mean() > 0.004:
            if stands is not None and (t - last_change > 0.09 or not still or last_change - still[-1][0] > 0.6):
                still.append((last_change, stands.copy()))
            last_change, before = t, small
        stands = picture
    still.append((last_change, stands.copy()))
    different = []
    for t, picture in still:
        small = cv2.resize(picture[..., :3], None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA).astype(np.int16)
        if any(s.shape == small.shape and (np.abs(small - s).max(axis=2) > 25).mean() < 0.002 for _, _, s in different[-40:]):
            continue
        different.append((t, picture, small))
    lines = []
    for t, picture, _ in different:
        for text, rect, fancy in read(reader, picture):
            known = next((x for x in lines if _shared(x.rect, rect) > 0.7 * max(_area(x.rect), _area(rect)) and
                          _alike(x.look, _gray(_cut(picture, x.rect))) > 0.8), None)
            if known is None:
                lines.append(Line(text, rect, picture, fancy, len(lines)))
    here, inks = {}, defaultdict(list)
    end = frames[-1][0]
    before = None
    for t, picture in pictures(frames):
        if picture is before:
            continue
        for x in lines:
            part = _cut(picture, x.rect)
            if before is not None and before.shape == picture.shape and np.array_equal(part, _cut(before, x.rect)):
                continue
            same = _alike(x.look, _gray(part)) if part.shape[:2] == x.look.shape else 0
            now = same > (0.72 if x.number in here else 0.8)
            if now and same < 0.95:  # faint letters: the shapes behind them alone, without the letters, look alike too
                now = _alike(_thin_lines(x.look), _thin_lines(_gray(part))) > 0.4
            if now and before is not None and len(inks[x.number]) < 15:  # over a moving picture, one look isn't exact
                inks[x.number].append(_with_missed_ones(picture, _ink(picture, x.rect, x.fancy), x.fancy))
            if now and x.number not in here:
                here[x.number] = t
            elif not now and x.number in here:
                x.lives.append([here.pop(x.number), t])
        before = picture
    for x in lines:
        if len(inks[x.number]) >= 5:
            x.ink = tuple(int(np.median(side)) for side in zip(*inks[x.number]))
        if x.number in here:
            x.lives.append([here[x.number], end])
        joined = []  # a light that passes over a text
        for a, b in x.lives:
            if joined and a - joined[-1][1] < 0.07:
                joined[-1][1] = b
            else:
                joined.append([a, b])
        x.lives = joined
    return lines


# ---- what Moji drew ----

def at(places, name, t):
    """Where that window was."""
    found = None
    for when, who, place in places:
        if when > t:
            break
        if who == name:
            found = place
    return found


def drawn(frames, places, inside_size):
    """[(time, picture of what lies over the inside of the game)], only when it changed. Empty pictures are None."""
    width, height = inside_size
    seen_since = [(t, place[4]) for t, who, place in places if who == "overlay"]
    came = [t for (t, now), before in zip(seen_since, [False] + [on for _, on in seen_since]) if now and not before]
    moments = sorted({t for t, who, _ in places} | {t + LATE for t in came})
    result, before, k = [], None, 0
    recorded = [(t, p) for t, p in pictures(frames)]
    times = [t for t, _ in recorded]

    def view(t, picture):
        overlay, game = at(places, "overlay", t), at(places, "game", t)
        if overlay is None or game is None or not overlay[4] or picture is None:
            return None
        if any(t - LATE < when <= t for when in came):  # its first new picture isn't recorded yet, only what it showed earlier
            return None
        dx, dy = game[0] - overlay[0], game[1] - overlay[1]
        whole = np.zeros((height, width, 4), np.uint8)
        x0, y0 = max(0, dx), max(0, dy)
        part = picture[y0:dy + height, x0:dx + width] if dy + height > 0 and dx + width > 0 else picture[:0]
        if part.size:  # while the game is minimized, the two are far away from each other
            whole[y0 - dy:y0 - dy + part.shape[0], x0 - dx:x0 - dx + part.shape[1]] = part
        return whole if whole[..., 3].any() else None
    all_times = sorted([(t, 1, p) for t, p in recorded] + [(t, 0, None) for t in moments if times and t > times[0]], key=lambda x: x[:2])
    now = None
    for t, kind, picture in all_times:
        now = picture if kind else now
        seen = view(t, now)
        if (seen is None) != (before is None) or seen is not None and not np.array_equal(seen, before):
            result.append((t, seen))
            before = seen
    return result


def _strokes(part):
    """Which pixels are letters of a translation."""
    gray, solid = _gray(part), part[..., 3] > 235  # the soft edge of what covers the original isn't a letter
    if solid.sum() < 20:
        return np.zeros(solid.shape, bool)
    away = np.abs(gray - np.median(gray[solid]))
    return (away > max(45, 0.45 * np.percentile(away[solid], 99.5))) & solid


def _thin(part):
    """Which pixels are lines and not whole areas: the cover may show two colors, because what is behind it has two."""
    k = max(5, part.shape[0] // 3 | 1)
    solid = part[..., 3] > 235
    shape = np.ones((k, k), np.uint8)
    thin = cv2.morphologyEx(solid.astype(np.uint8), cv2.MORPH_TOPHAT, shape) > 0  # letters beside the cover
    if (area := solid & ~thin).any():
        gray = _gray(part)
        gray[~solid] = np.median(gray[area])
        thin |= np.maximum(cv2.morphologyEx(gray, cv2.MORPH_TOPHAT, shape), cv2.morphologyEx(gray, cv2.MORPH_BLACKHAT, shape)) > 30
    return thin


def _sharp(part):
    """Which pixels are letters because they are sharp: what covers the original is soft everywhere but at its ends."""
    solid = (part[..., 3] > 235).astype(np.uint8)
    gray = _gray(part)
    gray[solid == 0] = np.median(gray[solid > 0]) if solid.any() else 0
    k = max(5, part.shape[0] // 3 | 1)
    sharp = np.abs(gray - cv2.medianBlur(gray.astype(np.uint8), k)) > 50
    sharp &= cv2.erode(solid, np.ones((5, 5), np.uint8), borderValue=1) > 0
    sharp = cv2.morphologyEx(sharp.astype(np.uint8), cv2.MORPH_OPEN, np.ones((2, 1), np.uint8)) > 0
    # This can't see letters that stick out beside their cover, so then it says nothing
    columns, covered = np.flatnonzero(sharp.any(axis=0)), solid.mean(axis=0) > 0.6
    ends = np.flatnonzero(~covered[4:-4]) if len(covered) > 12 else [0]
    if not len(columns) or len(ends) or columns[0] < 6 or columns[-1] > part.shape[1] - 7:
        sharp[:] = False
    return sharp


def _of_one_color(part, marks):
    """Only the strokes with the color that most of the clearest ones have: a cover's edges have others."""
    if marks.sum() < 20:
        return marks
    colors, gray = part[..., :3].astype(np.int16), _gray(part)
    behind = np.median(gray[part[..., 3] > 235])
    clear = marks & (np.abs(gray - behind) >= np.percentile(np.abs(gray - behind)[marks], 60))
    usual = np.median(colors[clear], axis=0)
    own = marks & (np.abs(colors - usual).max(axis=2) <= 30)
    if own.sum() < 0.3 * marks.sum():
        return marks
    # Thin letters such as I and l are mixed with what is behind them, each of the three colors a little differently. And some are
    # beside the cover, where even their middle isn't solid
    cover = np.median(colors[part[..., 3] > 235], axis=0)
    low, high = np.minimum(cover, usual) - 30, np.maximum(cover, usual) + 30
    way = usual - cover
    share = ((colors - cover) @ way) / max(way @ way, 1)
    mixed = marks & ((colors >= low) & (colors <= high)).all(axis=2) & (share > 0.45)
    alpha = part[..., 3].astype(np.float32)
    clean = colors * (255 / np.maximum(alpha, 1))[..., None]
    beside = (alpha > 110) & (alpha <= 235) & (np.abs(clean - usual).max(axis=2) <= 40)
    return own | mixed | beside


def _same_drawing(a, b):
    """Whether two pictures show the same translation. What is behind it may change its color."""
    if a.shape != b.shape:
        return False
    x, y = _strokes(a), _strokes(b)
    if min(x.sum(), y.sum()) < 10:
        return bool(x.sum() < 10 and y.sum() < 10)
    # Which pixels count as letters depends a little on what is behind them. If the letters' own pixels are the same, they are
    if (np.abs(a[..., :3].astype(np.int16) - b[..., :3])[x | y].max(axis=1) <= 12).mean() > 0.97:
        return True
    grow = np.ones((3, 3), np.uint8)
    wide_x, wide_y = (cv2.dilate(m.astype(np.uint8), grow) > 0 for m in (x, y))
    return (x & ~wide_y).sum() <= 0.06 * x.sum() and (y & ~wide_x).sum() <= 0.06 * y.sum()


def _reach(x, picture, others=()):
    """The box of everything that was drawn together with a text's translation, on its own rows."""
    r = x.rect
    pad = max(3, (r[3] - r[1]) // 4)
    top, bottom = max(0, r[1] - pad), min(picture.shape[0], r[3] + pad)
    row = (picture[top:bottom, :, 3] > 100).any(axis=0)
    left, right = r[0], r[2]
    for o in others:  # up to the next text on the same row: the gap between their translations is the widest one there
        if o == r or min(o[3], r[3]) - max(o[1], r[1]) < 0.3 * min(o[3] - o[1], r[3] - r[1]):
            continue
        a, b = (o[2], r[0]) if o[2] <= r[0] + 4 else (r[2], o[0]) if o[0] >= r[2] - 4 else (0, 0)
        if b - a > 4:
            marks = np.zeros(b - a, bool)
            for begin, end in ((min(o[0], a), b), (a, max(r[2], b))) if o[2] <= r[0] + 4 else ((min(r[0], a), b), (a, max(o[2], b))):
                # Beside each of the two texts: by themselves, letters that stick out of their cover look like a cover
                marks |= _strokes(picture[top:bottom, begin:end])[:, a - begin:b - begin].any(axis=0)
            edges = np.flatnonzero(np.diff(np.concatenate(([1], marks.astype(int), [1]))))
            gaps = max(zip(edges[::2], edges[1::2]), key=lambda g: g[1] - g[0], default=(b - a, b - a))
            row[a + gaps[0]:a + gaps[1]] = False
    space = max(4, round(0.33 * (r[3] - r[1])))  # between two words
    while left > 0 and row[max(0, left - space):left].any():
        left -= 1
    while right < len(row) and row[right:right + space].any():
        right += 1
    return left, top, right, bottom


def judge(folder, reader=None):
    folder = Path(folder)
    about = json.loads((folder / "about.json").read_text(encoding="utf-8"))
    game = load(folder / "game.pkl")
    begin, end = about["steps"][0][0], about["steps"][-1][0]
    reader = reader or _reader(about["language"])
    watching = ThreadPoolExecutor(1).submit(_in_a_process, folder)  # goes through another recording, so it can run beside the rest
    lines = find_lines(game, reader)
    problems = defaultdict(list)

    def step_at(t):
        return next((n for s, n in reversed(about["steps"]) if s <= t), "before the start")

    def note(kind, t, text, detail=""):
        problems[kind].append((round(t - begin, 2), text, detail, step_at(t)))
    x0, y0, x1, y1 = about["inside"]
    seen = drawn(load(folder / "overlay.pkl"), about["places"], (x1 - x0, y1 - y0)) if (folder / "overlay.pkl").exists() else []
    times = [t for t, _ in seen]
    covers = _covering(about)
    moving = [t for t, who, _ in about["places"] if who == "game"]

    def is_moving(a, b):
        return any(a - 0.1 <= t <= b + 0.1 for t in moving[1:])

    def is_covered(x, t):
        game_at = at(about["places"], "game", t)
        if game_at is None or game_at[0] < -30000:
            return True
        r = [x.rect[0] + game_at[0], x.rect[1] + game_at[1], x.rect[2] + game_at[0], x.rect[3] + game_at[1]]
        return any(a - 0.1 <= t <= b + 0.15 and _shared(rect, r) for a, b, rect in covers)
    delays, waited, shown_before, pages, turns = [], [], {}, defaultdict(list), defaultdict(list)
    for x in lines:
        x.good = False
        for start, stop in x.lives:
            life = dict(line=x, start=start, stop=stop, first=None, was_known=x.number in shown_before)
            pages[_page(pages, start)].append(life)
            reference, region, gap, changed = None, None, None, False
            begin_at = np.searchsorted(times, start - 1e-6, "right") - 1
            # The translation of the line before may wait for this one, see below. Until then it isn't this one's
            waits = any(abs(e - start) < GONE_WITHIN and _next_line(o, e, lines) is x for o in lines for _, e in o.lives)
            for k in range(max(begin_at, 0), len(seen)):
                t, picture = seen[k]
                t = max(t, start)
                if t >= stop - FRAME:
                    break
                covered = is_covered(x, t)
                here = picture is not None and float((_cut(picture, x.rect)[..., 3] > 100).mean()) >= 0.5
                if here and reference is None:
                    earlier = seen[begin_at][1] if begin_at >= 0 else None
                    if k == begin_at or (waits or t - start < GONE_WITHIN) and earlier is not None and \
                            _same_drawing(_cut(earlier, x.rect), _cut(picture, x.rect)):
                        continue  # still what was there before this text
                    life["first"] = life["first"] or t
                    if k + 1 < len(seen) and seen[k + 1][0] - life["first"] < FADES_IN and min(seen[k + 1][0], stop) - t < SETTLED:
                        continue  # it is still fading in
                    region = _reach(x, picture, [y.rect for y in lines if any(a2 <= t < b2 for a2, b2 in y.lives)])
                    reference = _cut(picture, region).copy()
                    life["reference"], life["region"] = reference, region
                    shown_before[x.number] = True
                    continue  # whether it is in its place, and says the right thing, is checked by reading.py
                if reference is None:
                    continue
                if not here and not covered and gap is None and not is_moving(t, t):
                    gap = t
                elif here and gap is not None:
                    if t - gap > 0.005:
                        note("blink", gap, x.text, f"gone for {t - gap:.2f} s")
                    gap = None
                if here and not changed and not is_moving(t, t) and not _same_drawing(reference, _cut(picture, region)):
                    core = x.rect  # another label next to it may have come up inside the wider box
                    a, b = (core[0] - region[0], core[1] - region[1]), (core[2] - region[0], core[3] - region[1])
                    if not _same_drawing(reference[max(a[1], 0):b[1], max(a[0], 0):b[0]], _cut(picture, core)):
                        note("changed", t, x.text)
                        changed = True
                        reference = _cut(picture, region).copy()
                        life["reference"] = reference
            if gap is not None and stop - gap > FRAME and stop < end:
                note("blink", gap, x.text, f"gone for the last {stop - gap:.2f} s")
            # When the text went away, its translation has to go too
            if reference is not None and stop < end - GONE_WITHIN:
                k = max(np.searchsorted(times, stop, "right") - 1, 0)
                core = x.rect
                a = max(core[0] - region[0], 0), max(core[1] - region[1], 0)
                old = reference[a[1]:a[1] + core[3] - core[1], a[0]:a[0] + core[2] - core[0]]
                left = None
                for t, picture in seen[k:]:
                    if picture is None or float((_cut(picture, core)[..., 3] > 100).mean()) < 0.5 or not _same_drawing(old, _cut(picture, core)):
                        left = max(0.0, t - stop)
                        break
                left = end - stop if left is None else left
                if any(a2 <= stop + left and b2 >= stop and y is not x and letters(y.text) == letters(x.text) and _shared(y.rect, x.rect) for y in lines for a2, b2 in y.lives):
                    left = 0.0  # the same text is there again
                if left > GONE_WITHIN and (y := _next_line(x, stop, lines)):
                    # One line of a dialogue or of subtitles after the other in the same place: the old translation may wait for the next
                    # one, but it has to be gone together with that line, and nothing else may have changed
                    y_stop = next(b2 for a2, b2 in y.lives if abs(a2 - stop) < GONE_WITHIN)
                    waited.append(left)
                    left = 0.0 if stop + left <= y_stop + GONE_WITHIN else stop + left - y_stop
                delays.append(left)
                turns[_page(turns, stop)].append(left)
                if left > GONE_WITHIN and not is_covered(x, stop):
                    note("old translation stays", stop, x.text, f"{left:.2f} s")
    _strays(seen, lines, game, note, is_moving, end)
    looks = _looks(about, reader, game, seen, note, lines)
    counts = _shares(pages, end, looks)
    windows, looked_at, found = watching.result()
    for problem in found:
        note(*problem)
    speed = _speed(pages, end)
    # A page turn is three texts or more that go together. For how long could the old English be seen on the new page?
    page_turns = [round(max(v), 3) for v in turns.values() if len(v) >= 3]
    result = dict(round=folder.name, language=about["language"], moji=about["moji"], problems={k: v for k, v in problems.items()},
                  left=[round(float(np.median(delays)), 3), round(max(delays), 3)] if delays else None, page_turns=page_turns,
                  waited=[round(w, 3) for w in waited], pictures_on_windows=windows,
                  pictures_checked=looked_at, texts=sum(len(x.lives) for x in lines), load=about["load"], **counts, **speed,
                  frames=_frames(game, about))
    if "-t" in sys.argv:
        print("begin", begin)
    (folder / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    return result


def _next_line(x, stop, lines):
    """The one line that took the place of this one, if nothing else changed at that moment."""
    gone = [y for y in lines if any(abs(b - stop) < GONE_WITHIN for _, b in y.lives)]
    came = [y for y in lines if any(abs(a - stop) < GONE_WITHIN for a, _ in y.lives)]
    if len(gone) > 2 or not 0 < len(came) <= 2:
        return None
    r = x.rect
    return next((y for y in came if y is not x and min(y.rect[3], r[3]) - max(y.rect[1], r[1]) > 0.5 * min(y.rect[3] - y.rect[1], r[3] - r[1]) and
                 min(y.rect[2], r[2]) > max(y.rect[0], r[0])), None)


def _page(pages, start):
    return next((p for p in pages if abs(p - start) < 0.12), start)


def _is_one_for_both(x, picture, alive):
    """Whether this line and the next one below or above it, which were read as two texts, are one sentence with one translation of a
    single line. That one belongs in the middle between them."""
    for y in alive:
        upper, lower = sorted((x.rect, y.rect), key=lambda r: r[1])
        if y is x or abs(upper[0] - lower[0]) > 4 or not -6 < lower[1] - upper[3] < 0.7 * (upper[3] - upper[1]):
            continue
        both = min(upper[0], lower[0]), upper[1], max(upper[2], lower[2]), lower[3]
        part = _cut(picture, both)
        rows = np.flatnonzero((_strokes(part) & _thin(part)).any(axis=1))
        if len(rows) and np.diff(rows).max(initial=1) <= 4 and abs(rows[0] + rows[-1] - (both[3] - both[1])) / 2 <= AWAY + 1:
            return True
    return False


def _place(x, reference, region, tell):
    """Is the translation where the text is? It may line up with it on the left, in the middle or on the right."""
    marks = _strokes(reference) & _thin(reference)
    marks = _of_one_color(reference, marks)
    # A title is measured by its color, like the original: a cover over a large title has soft edges in the middle of it
    colored = _colored(reference) & (reference[..., 3] > 200) if getattr(x, "fancy", False) else marks & False
    marks = colored if np.count_nonzero(colored) > 60 else marks
    _, pieces, sizes, _ = cv2.connectedComponentsWithStats(marks.astype(np.uint8), connectivity=8)
    # The edge of a cover is as tall as it, or a line of a pixel or two along it. The strip is half as tall again as the text
    edge = (sizes[:, 3] > 0.85 * marks.shape[0]) | (sizes[:, 3] <= 2) & (sizes[:, 2] > 0.6 * marks.shape[0])  # the bar of a T is shorter
    if (left_over := marks & ~edge[pieces]).any():
        marks = left_over
    # What lies completely above or below the letters is the edge of a cover
    tall = (sizes[:, 3] >= 0.3 * marks.shape[0]) & ~edge
    tall[0] = False
    if tall.any():
        top, bottom = sizes[tall, 1].min(), (sizes[tall, 1] + sizes[tall, 3]).max()
        outside = (sizes[:, 1] >= bottom - 1) | (sizes[:, 1] + sizes[:, 3] <= top + 1)
        marks = marks & ~outside[pieces]
    if np.count_nonzero(marks.any(axis=1)) < 3 or "#" in x.text:  # of several lines, only the whole has to fit
        return
    # Dark letters on something dark: only a few of their strokes were found, but the OCR saw where they begin and end
    a = x.ink if x.ink[2] - x.ink[0] >= 0.75 * (x.rect[2] - x.rect[0]) else (x.rect[0] + 2, x.ink[1], x.rect[2] - 2, x.ink[3])
    found = []
    for way in (marks, _sharp(reference)):  # two ways to find the letters. One alone is misled by what the cover shows
        rows, columns = np.flatnonzero(way.any(axis=1)), np.flatnonzero(way.any(axis=0))
        if len(rows) < 3:
            continue
        left, top, right, bottom = region[0] + columns[0], region[1] + rows[0], region[0] + columns[-1] + 1, region[1] + rows[-1] + 1
        across = min(abs(left - a[0]), abs(right - a[2]), abs(left + right - a[0] - a[2]) / 2)
        middle, quarter = (a[1] + a[3]) / 2, (bottom - top) / 4
        down = max(top + quarter - middle, middle - bottom + quarter, 0)
        found.append((across > AWAY or down > AWAY, across, down, (int(left), int(top), int(right), int(bottom))))
    if found and all(is_away for is_away, *_ in found):
        _, across, down, box = found[0]
        tell(f"{across:.0f} pixels across, {down:.0f} down. Text {tuple(map(int, a))}, translation {box}")


def _is_second_line(box, boxes, alive, picture, before):
    """Whether this is the next line of the translation right above it. They came up in the same picture then, below each other."""
    def is_drawn(where, r):
        return where is not None and float((_cut(where, r)[..., 3] > 100).mean()) > 0.2
    if is_drawn(before, box):
        return False
    for b in boxes:
        above = tuple(2 * int(v) for v in (b[0], b[1], b[0] + b[2], b[1] + b[3]))
        if above[1] < box[1] and -6 <= box[1] - above[3] < 0.6 * (box[3] - box[1]) and abs(above[0] - box[0]) <= 8 and \
                not is_drawn(before, above) and any(_shared(above, r) > 0.15 * min(_area(above), _area(r)) for r in alive):
            return True
    return False


def _strays(seen, lines, game, note, is_moving, end):
    """Translations where no text is, and where the picture has changed since they were drawn, or never had a text."""
    clean = iter(pictures(game))
    history, now, reported = [], next(clean), set()
    for k, (t, picture) in enumerate(seen):
        until = seen[k + 1][0] if k + 1 < len(seen) else end
        if picture is None or until - t < 0.005 and False:
            continue
        for moment in {t, min(until, t + GONE_WITHIN + 0.02), until - 0.001}:
            alive = [x.rect for x in lines if any(a - 0.05 <= moment <= b + GONE_WITHIN for a, b in x.lives)]
            if is_moving(moment, moment) or not t <= moment <= until:
                continue
            solid = (picture[::2, ::2, 3] > 100).astype(np.uint8)
            joined = cv2.morphologyEx(solid, cv2.MORPH_CLOSE, np.ones((5, 25), np.uint8))  # the words of a line belong together
            count, _, boxes, _ = cv2.connectedComponentsWithStats(joined)
            for b in boxes[1:]:
                box = tuple(2 * int(v) for v in (b[0], b[1], b[0] + b[2], b[1] + b[3]))
                if b[4] < 60 or any(_shared(box, r) > 0.15 * min(_area(box), _area(r)) for r in alive):
                    continue
                if any(_shared(box, r) > 0.5 * _area(box) for r in reported):
                    continue
                if _is_second_line(box, boxes[1:], alive, picture, seen[k - 1][1] if k else None):
                    continue
                gone = [x for x in lines if _shared(box, x.rect) > 0.15 * min(_area(box), _area(x.rect)) and any(e < moment for _, e in x.lives)]
                if gone:  # it is known what stood there, and it is no longer there
                    reported.add(box)
                    last = max(e for x in gone for _, e in x.lives if e < moment)
                    note("late translation of an old page" if t > last + GONE_WITHIN else "old translation stays", moment, gone[0].text, f"at {box}")


def _looks(about, reader, game, seen, note, lines):
    """What somebody would see in the moments in which the translations stood still. Each thing that is wrong is noted once for each time
    that a page was open, not for every moment."""
    official = reading.Official(about["language"])
    looks = reading.look_at_all(reader, official, game, seen, about["steps"], reading.Meanings(about["language"], official))
    before = set()
    for t, texts in looks:
        now = set()
        for s in texts:
            for kind, detail in s.wrong:
                if kind == "words without a text" and any(a - 0.05 <= t <= b + GONE_WITHIN and _shared(x.rect, s.block.rect) for x in lines for a, b in x.lives):
                    continue  # over a moving picture, the reader misses a text now and then
                now.add(key := (kind, s.block.meaning or s.block.text, round(s.block.rect[0] / 40), round(s.block.rect[1] / 40)))
                if key not in before:
                    note(kind, t, s.block.text, detail)
        before = now
    return looks


def _can_be_read(life, end, looks):
    """Whether there was English in the place of this text when it was last seen. A cover without letters is no translation."""
    if life["first"] is None:
        return False
    x, stop = life["line"], min(life["stop"], end)
    for t, texts in reversed(looks):
        if life["first"] < t < stop:  # before that it was only slow, which is measured by itself
            for s in texts:
                if any(_shared(r, x.rect) > 0.5 * min(_area(r), _area(x.rect)) for r in s.block.rects):
                    return bool(s.labels) or any(kind == "two labels as one" for kind, _ in s.wrong)
    return True


def _shares(pages, end, looks):
    """How much of the text on pages that stayed for a while was translated in the end."""
    counts = {"plain": [0, 0], "fancy": [0, 0]}
    missed = []
    for start, lives in pages.items():
        for life in lives:
            if min(life["stop"], end) - life["start"] < 2.0 or len(letters(life["line"].text)) < 2:
                continue
            kind = counts["fancy" if life["line"].fancy else "plain"]
            kind[1] += 1
            life["read"] = _can_be_read(life, end, looks)
            kind[0] += life["read"]
            if not life["read"]:
                missed.append(life["line"].text)
    return dict(translated=counts, missed=missed)


def _speed(pages, end):
    """Seconds until 95 of 100 texts of a page can be read, for new pages, pages that were there before, and single lines. A text that was
    never translated took at least as long as it was there."""
    def took(life):
        return (life["first"] if life["first"] is not None and life.get("read", True) else min(life["stop"], end)) - life["start"]
    kinds = {"new_page": [], "visited_page": [], "single_line": []}
    for start, lives in pages.items():
        lives = [x for x in lives if len(letters(x["line"].text)) > 1 and min(x["stop"], end) - x["start"] > 1.0]
        got = sorted(map(took, lives))
        if not got or all(x["first"] is None for x in lives) and max(got) < 1.5:
            continue
        enough = got[max(0, int(np.ceil(0.95 * len(got))) - 1)]
        known = sum(x["was_known"] for x in lives)
        kind = "single_line" if len(lives) < 3 else "visited_page" if known > 0.8 * len(lives) else "new_page"
        if kind == "new_page":
            fresh = sorted(took(x) for x in lives if not x["was_known"])
            enough = fresh[max(0, int(np.ceil(0.95 * len(fresh))) - 1)]
        kinds[kind].append(round(float(enough), 3))
    return kinds


def _taskbar(about):
    """[(from, until, rect)] in which the Windows taskbar was up over the bottom of the screen. It lies in front of everything."""
    found, end = [], about["steps"][-1][0]
    seen = [(t, place) for t, who, place in about["places"] if who == "taskbar"]
    left, top, width, height = about["screen"]
    for i, (t, (x0, y0, x1, y1, visible)) in enumerate(seen):
        rect = max(x0, left), max(y0, top), min(x1, left + width), min(y1, top + height)
        if visible and rect[2] - rect[0] > 4 and rect[3] - rect[1] > 4:
            found.append((t, seen[i + 1][0] if i + 1 < len(seen) else end + 9, rect))
    return found


def _covering(about):
    """[(from, until, rect)] in which another window lay over the game."""
    found, now = [], {}
    fronts = [t for t, n in about["steps"] if n == "the game comes to the front"]
    for w in about["windows"]:
        name = w["name"]
        if name == "background":
            continue
        if name in now:
            found.append((now[name][0], w["t"], now[name][1]))
            del now[name]
        if w["what"] not in ("minimize", "close"):
            now[name] = w["t"], w["inside"]
    end = about["steps"][-1][0]
    found += [(a, end, r) for a, r in now.values()]
    cut = []
    for a, b, r in found:
        front = next((t for t in fronts if a < t < b), None)
        cut.append((a, front or b, (r[0] - 12, r[1] - 50, r[2] + 12, r[3] + 12)))
    return cut + _taskbar(about)


def _in_a_process(folder):
    with ProcessPoolExecutor(1) as other:
        return other.submit(_windows_in, folder).result()


def _windows_in(folder):
    found = []
    about = json.loads((folder / "about.json").read_text(encoding="utf-8"))
    return *_on_windows(folder, about, lambda *problem: found.append(problem)), found


def _on_windows(folder, about, note):
    """In how many pictures something lay on a window that isn't the game's. Its page never changes, so any difference counts."""
    looks = {n: cv2.imdecode(np.fromfile(folder / f"{n}.png", np.uint8), cv2.IMREAD_COLOR) for n in ("browser", "whole") if (folder / f"{n}.png").exists()}
    if not looks:
        return 0, 0
    left, top = about["screen"][:2]
    events = [w for w in about["windows"] if w["name"] in looks]
    fronts = [t for t, n in about["steps"] if n == "the game comes to the front"]
    bad = checked = 0
    bars = _taskbar(about)
    before, noted = None, {}
    for t, picture in pictures(load(folder / "screen.pkl")):
        fresh, before = picture is not before, picture
        states = {}
        for w in events:
            if w["t"] > t:
                break
            states.setdefault(w["name"], []).append(w)
        for name, past in states.items():
            last = past[-1]
            if last["what"] in ("close", "minimize") or name == "browser" and (w := states.get("whole")) and (w[-1]["what"] != "close" or t - w[-1]["t"] < ANIMATION):
                continue
            opened = max(w["t"] for w in past if w["what"] in ("open", "restore"))
            shown = max(w["t"] for w in past if w["what"] in ("open", "front", "restore"))
            if t - opened < ANIMATION or t - shown < 0.05 or any(shown < f < t for f in fronts):
                continue
            look, least = looks[name], None
            for w in [w for w in past if t - w["t"] < 0.08] or [last]:
                if abs(look.shape[1] - (w["inside"][2] - w["inside"][0])) > 3:
                    raise RuntimeError(f"The picture of the window {name} has another size")
                for dx, dy in ((0, 0), (0, 1), (1, 0), (0, -1), (-1, 0), (1, 1), (-1, -1), (1, -1), (-1, 1)):  # Qt rounds to a pixel here or there
                    if least is not None and least.sum() <= 40:
                        break
                    x, y = w["inside"][0] - left + dx, w["inside"][1] - top + dy
                    a, b = max(0, -x), max(0, -y)
                    part = picture[y + b:y + look.shape[0], x + a:x + look.shape[1], :3]
                    own = look[b:b + part.shape[0], a:a + part.shape[1]]
                    differs = np.abs(part.astype(np.int16) - own).max(axis=2) > 48
                    for a0, b0, bar in bars:  # only this strip: the rest of the window has to look as it does without Moji
                        if a0 <= t < b0:
                            differs[max(0, bar[1] - 2 - top - y - b):max(0, bar[3] - top - y - b), max(0, bar[0] - left - x - a):max(0, bar[2] - left - x - a)] = False
                    differs = differs[4:-14, 12:-12]
                    least = differs if least is None or differs.sum() < least.sum() else least
            checked += 1
            if least is None or least.sum() <= 40:
                noted.pop(name, None)
            else:
                bad += 1
                if fresh or name not in noted:  # also one that came while nobody looked, and just stayed there
                    noted[name] = True
                    note("on another window", t, name, f"{int(least.sum())} pixels")
    return bad, checked


def _frames(game, about):
    """Pictures per second that the game drew while something moved in it."""
    steps = dict((n, t) for t, n in about["steps"])
    if "driving" not in steps:
        return None
    a, b = steps["driving"], steps["the pause menu"]
    count = sum(a <= t < b for t, _ in game)
    return round(count / (b - a), 1)


def show(result):
    counts = {k: len(v) for k, v in result["problems"].items()}
    share = {k: f"{a}/{b}" for k, (a, b) in result["translated"].items()}
    turns = result["page_turns"]
    print(f"{result['round']}: on windows {result['pictures_on_windows']} of {result['pictures_checked']}, {counts}, translated {share}, "
          f"old gone {result['left']}, page turns {np.median(turns) if turns else 0:.3f}/{max(turns, default=0):.3f}, new pages {result['new_page']}, visited {result['visited_page']}, lines {result['single_line']}, "
          f"frames {result['frames']}", flush=True)


def main():
    folders = [a for a in sys.argv[1:] if not a.startswith("-")]
    with ProcessPoolExecutor(min(4, len(folders))) as pool:
        for result in pool.map(judge, folders):
            show(result)
            if "-v" in sys.argv:
                for kind, found in result["problems"].items():
                    for t, text, detail, step in found[:12]:
                        print(f"    {kind}: {t} s, {text}, {detail} ({step})")
                print("    not translated:", result["missed"])


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
