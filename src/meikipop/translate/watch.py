# meikipop/translate/watch.py
"""Notices from the pixels alone whether text is still where it was read.

This is what lets a translation disappear at once when something covers its text, stay when the OCR misses the
text, and move along when the text moves. It has to be quick: it runs many times a second.

Text is compared cell by cell (about one character each). So a window that covers a few characters is noticed,
while a video playing behind the letters, or a menu item that lights up, is not mistaken for new text.
"""
import copy

import cv2
import numpy as np

cv2.setNumThreads(1)   # these pictures are tiny: sharing the work between processor cores costs more than it saves

SAME = "same"          # nothing changed
KEPT = "kept"          # the text is still there, but its background or color changed
PARTLY = "partly"      # a few characters changed and nothing around them did, for example a countdown
GONE = "gone"          # covered, moved or replaced

NOTICEABLE = 16        # color difference (0-255) that counts as a change
FAINT = 40              # a smooth change up to here is light that shines through, such as a film behind a game's dialogue box
LETTER_CHANGE = 40     # letters may differ this much, because video compression and soft edges are never exact
SLIP = 0.08         # share of a character that may differ while it still counts as exactly the same
STEP = 3               # text may wobble by this many pixels without counting as moved
SWAY = 0.35            # labels in games float up and down a little: by this share of their size, they stay the same text
LONGEST_SAMPLE = 320   # pixels of a line that are searched for when text has moved


def difference(a, b):
    d = cv2.absdiff(a, b)
    return np.maximum(np.maximum(d[..., 0], d[..., 1]), d[..., 2])


def _inside(rect, frame):
    return rect[0] >= 0 and rect[1] >= 0 and rect[2] <= frame.shape[1] and rect[3] <= frame.shape[0]


def cut(frame, rect):
    return frame[rect[1]:rect[3], rect[0]:rect[2], :3]


def clip(rect, frame):
    return (max(0, int(rect[0])), max(0, int(rect[1])),
            min(frame.shape[1], int(rect[2])), min(frame.shape[0], int(rect[3])))


def shifted(rect, dx, dy):
    return rect[0] + dx, rect[1] + dy, rect[2] + dx, rect[3] + dy


def area_changed(before, now) -> bool:
    """Whether something appeared in an area that holds no text, ignoring tiny things like a text cursor."""
    if before.shape != now.shape:
        return True
    if not before.size:
        return False
    changed = (difference(before, now) > NOTICEABLE).astype(np.uint8) * 255
    if not changed.any():
        return False
    tiles = cv2.resize(changed, (max(1, changed.shape[1] // 12), max(1, changed.shape[0] // 12)),
                       interpolation=cv2.INTER_AREA)
    return bool(tiles.max() > 0.25 * 255) or float(changed.mean()) > 0.04 * 255


def _is_shadow(before, now, changed) -> bool:
    """Whether nothing lies on top: all that changed is the soft shadow of a window nearby, or something moving that
    shines through faintly. Neither has an edge, but whatever is on top does."""
    a, b = before.astype(np.int16), now.astype(np.int16)
    # The edge of a window is a whole row or column, unlike the letters, which get darker too
    d = (b - a).max(axis=2)
    if max(np.abs(np.diff(d, axis=0)).mean(axis=1).max(initial=0), np.abs(np.diff(d, axis=1)).mean(axis=0).max(initial=0)) > NOTICEABLE / 2:
        return False
    if np.percentile(difference(before, now)[changed], 98) <= FAINT:
        return True
    light, dark = np.maximum(a.max(axis=2), 1), np.maximum(b.max(axis=2), 1)
    share = dark / light
    same_color = np.abs(b - a * share[..., None]).max(axis=2) <= NOTICEABLE
    return bool((same_color & (share > 0.6) & (share < 1.7))[changed].mean() >= 0.98)


def changed_areas(before, now, at) -> tuple:
    """Where in an area something appeared, as rects in screenshot pixels. `at` is the rect of the area."""
    if before.shape != now.shape or not before.size:
        return ()
    changed = difference(before, now) > NOTICEABLE
    if not changed.any() or _is_shadow(before, now, changed):
        return ()
    changed = changed.astype(np.uint8) * 255
    h, w = changed.shape
    rows, columns = max(1, round(h / 8)), max(1, round(w / 8))
    tiles = cv2.resize(changed, (columns, rows), interpolation=cv2.INTER_AREA) > 0.25 * 255
    if tiles.sum() < 6:  # a text cursor or the mouse pointer
        return ()
    found = []
    for row in range(rows):
        edges = np.flatnonzero(np.diff(np.concatenate(([0], tiles[row], [0]))))
        found += [(at[0] + int(a * w / columns), at[1] + int(row * h / rows),
                   at[0] + int(np.ceil(b * w / columns)), at[1] + int(np.ceil((row + 1) * h / rows)))
                  for a, b in zip(edges[::2], edges[1::2])]
    return tuple(found)


def are_strokes(before, now, areas, at) -> bool:
    """Whether what appeared in these areas is text on the same background as before, and not a window or a menu."""
    mask = np.zeros(now.shape[:2], bool)
    for x0, y0, x1, y1 in areas:
        mask[max(0, y0 - at[1]):y1 - at[1], max(0, x0 - at[0]):x1 - at[0]] = True
    return bool(mask.any()) and float((difference(before, now)[mask] > NOTICEABLE).mean()) < 0.7


def outside(areas, rects) -> tuple:
    """The parts of the areas that don't lie in any of the rects."""
    for x0, y0, x1, y1 in rects:
        parts = []
        for a in areas:
            left, top, right, bottom = max(a[0], x0), max(a[1], y0), min(a[2], x1), min(a[3], y1)
            if left >= right or top >= bottom:
                parts.append(a)
                continue
            around = (a[0], a[1], a[2], top), (a[0], bottom, a[2], a[3]), (a[0], top, left, bottom), (right, top, a[2], bottom)
            parts += [p for p in around if p[0] < p[2] and p[1] < p[3]]
        areas = parts
    return tuple(areas)


class Watched:
    """Remembers what one text looked like. `frame` is a BGRA screenshot, `lines` are its lines in pixels.
    `letters` and `color` (RGB) are what look.py found out about the letters."""

    def __init__(self, frame, lines, size, vertical=False, letters=None, letters_at=(0, 0), color=None):
        lines = [clip(r, frame) for r in lines]
        lines = [r for r in lines if r[2] - r[0] >= 2 and r[3] - r[1] >= 2]
        self.ok = bool(lines)
        self.size = size
        if not lines:
            return
        margin = max(STEP + 1, round(size * SWAY))
        box = (min(r[0] for r in lines), min(r[1] for r in lines), max(r[2] for r in lines), max(r[3] for r in lines))
        self.rect = clip((box[0] - margin, box[1] - margin, box[2] + margin, box[3] + margin), frame)
        x, y = self.rect[:2]
        self.first = cut(frame, self.rect).copy()  # the letters are always compared with how they were read
        self.last = self.first
        self.sway = 0, 0        # how far the letters are from there now, if they only move a little
        self.recolored = False  # whether the letters have another color now than when they were read
        self.strokes_before = None, 0  # see is_complete
        shape = self.first.shape[:2]
        self.cells = np.zeros(shape, np.int32)     # 0 is around the text
        count = 0
        for x0, y0, x1, y1 in lines:
            a, b = (y0 - y, y1 - y) if vertical else (x0 - x, x1 - x)
            parts = np.linspace(a, b, max(1, round((b - a) / max(size, 6))) + 1).astype(int)
            for start, end in zip(parts, parts[1:]):
                count += 1
                if vertical:
                    self.cells[start:end, x0 - x:x1 - x] = count
                else:
                    self.cells[y0 - y:y1 - y, start:end] = count
        self.lines, self.vertical = [shifted(r, -x, -y) for r in lines], vertical
        self.count = count + 1
        self.sizes = np.maximum(np.bincount(self.cells.ravel(), minlength=self.count), 1)
        self.gray = cv2.cvtColor(self.first, cv2.COLOR_BGR2GRAY).astype(np.float32)
        self._find_letters(letters, letters_at, color)
        widest = max(lines, key=lambda r: (r[2] - r[0]) * (r[3] - r[1]))
        if vertical:
            widest = (*widest[:3], min(widest[3], widest[1] + LONGEST_SAMPLE))
        else:
            widest = (widest[0], widest[1], min(widest[2], widest[0] + LONGEST_SAMPLE), widest[3])
        self.sample_at = widest[0] - x, widest[1] - y
        self.sample = self.gray[widest[1] - y:widest[3] - y, widest[0] - x:widest[2] - x].astype(np.uint8)

    def _find_letters(self, letters, at, color):
        text = self.cells > 0
        mask = np.zeros(text.shape, bool)
        if letters is not None:  # already worked out by look.py, in its own crop of the screenshot
            dx, dy = self.rect[0] - at[0], self.rect[1] - at[1]
            part = letters[max(0, dy):max(0, dy + text.shape[0]), max(0, dx):max(0, dx + text.shape[1])]
            mask[max(0, -dy):max(0, -dy) + part.shape[0], max(0, -dx):max(0, -dx) + part.shape[1]] = part
            mask &= text
        if not mask.any():
            around = self.first[~text] if (~text).any() else self.first.reshape(-1, 3)
            away = np.abs(self.first.astype(np.int16) - np.median(around, axis=0).astype(np.int16)).max(axis=2)
            mask = text & (away > 0.5 * max(np.percentile(away[text], 98), 1))
        self.letters = mask
        self.letter_count = np.bincount(self.cells[mask], minlength=self.count)
        self.color = np.median(self.first[mask], axis=0) if mask.any() else np.zeros(3)
        # Subtitles often have a dark line around white letters: about 0.4 of their pixels. Without one it is about 0.
        # The median of white and black can be gray, which is nowhere in the text
        self.outlined = False
        if color is not None and mask.any():
            color = np.array(color[::-1], float)
            away = np.abs(self.first[mask] - color).max(axis=1)
            # look.py may have chosen a color that is easier to read, so make sure that the letters really have it
            self.outlined = bool((away > 150).mean() > 0.2 and (away <= LETTER_CHANGE).mean() > 0.2)
            if self.outlined:
                self.color = color
            # A glow or a colorful picture around the letters easily gets into the mask. Only the letters stay the same
            own = mask & (np.abs(self.first - color).max(axis=2) <= LETTER_CHANGE)
            count = np.bincount(self.cells[own], minlength=self.count)[1:]
            typical = np.median(count)
            if typical >= 12 and (count[self.letter_count[1:] >= 4] >= 0.2 * typical).all():
                self.letters, self.letter_count, self.color = own, np.bincount(self.cells[own], minlength=self.count), color
        n = self.sizes
        self.mean = np.bincount(self.cells.ravel(), self.gray.ravel(), self.count) / n
        self.spread = np.sqrt(np.maximum(
            np.bincount(self.cells.ravel(), (self.gray ** 2).ravel(), self.count) / n - self.mean ** 2, 0))
        self.like_letters = self._like_letters(self.first)

    def learn(self, earlier):
        """`earlier` is the same text in an older screenshot. What looked like letters but has changed since then was
        only the background, for example the dark parts of a video around letters with a black outline."""
        x0, y0 = max(self.rect[0], earlier.rect[0]), max(self.rect[1], earlier.rect[1])
        x1, y1 = min(self.rect[2], earlier.rect[2]), min(self.rect[3], earlier.rect[3])
        if x1 <= x0 or y1 <= y0:
            return
        mine = np.s_[y0 - self.rect[1]:y1 - self.rect[1], x0 - self.rect[0]:x1 - self.rect[0]]
        its = np.s_[y0 - earlier.rect[1]:y1 - earlier.rect[1], x0 - earlier.rect[0]:x1 - earlier.rect[0]]
        kept = self.letters.copy()
        kept[mine] &= difference(self.first[mine], earlier.first[its]) <= LETTER_CHANGE
        count = np.bincount(self.cells[kept], minlength=self.count)
        useful = self.letter_count[1:] >= 4
        if useful.any() and (count[1:][useful] >= np.maximum(4, 0.3 * self.letter_count[1:][useful])).all():
            self.letters, self.letter_count = kept, count
            self.like_letters = self._like_letters(self.first)

    def _in_letter_color(self, picture):
        low, high = np.ceil(self.color - LETTER_CHANGE), np.floor(self.color + LETTER_CHANGE)
        return cv2.inRange(np.ascontiguousarray(picture), tuple(map(float, low)), tuple(map(float, high))) > 0

    def _like_letters(self, now):
        """Per cell, how much of the space between the letters has the color of the letters."""
        near = self._in_letter_color(now)
        between = np.maximum(self.sizes - self.letter_count, 1)
        return np.bincount(self.cells[near & ~self.letters], minlength=self.count) / between

    def _spread_of(self, now, gray=None, mean=None):
        """Per cell, how much the brightness varies: about 0 where there are no characters."""
        flat = self.cells.ravel()
        gray = (cv2.cvtColor(now, cv2.COLOR_BGR2GRAY).astype(np.float32) if gray is None else gray).ravel()
        mean = np.bincount(flat, gray, self.count) / self.sizes if mean is None else mean
        return np.sqrt(np.maximum(np.bincount(flat, gray ** 2, self.count) / self.sizes - mean ** 2, 0))

    def can_tell(self, frame) -> bool:
        """False while the background has the color of the letters, as in a bright scene behind white subtitles.
        Letters with an outline can be seen on any background."""
        if self.outlined or not _inside(self.rect, frame):
            return True
        now = cut(frame, self.rect)[self.cells == 0]
        return not now.size or float((np.abs(now.astype(np.int16) - self.color.astype(np.int16)).max(axis=1)
                                      <= 1.5 * LETTER_CHANGE).mean()) < 0.15

    def strokes_here(self, frame) -> bool:
        """Whether most of the area still varies as much as text does. A moving picture can do that too."""
        if not _inside(self.rect, frame):
            return False
        useful = self.letter_count[1:] >= 4
        now = cut(frame, self.rect)
        if self.outlined and np.count_nonzero(self._in_letter_color(now) & (self.cells > 0)) < 0.1 * self.letter_count[1:].sum():
            return False  # letters with an outline have their color in front of any picture, and none of it is left
        varied = self._spread_of(now)[1:] >= 0.4 * self.spread[1:]
        return bool(useful.any() and varied[useful].mean() >= 0.5)

    def text_here(self, frame) -> bool:
        """Whether there is still some text in this color and place, whatever it says. Letters are thin, so a window
        or a bright sky in the same color doesn't count."""
        if not _inside(self.rect, frame) or not self.letters.any():
            return False
        now = cut(frame, self.rect)
        near = (np.abs(now.astype(np.int16) - self.color.astype(np.int16)).max(axis=2) <= LETTER_CHANGE).astype(np.uint8)
        k = max(3, round(self.size * 0.3))
        thin = (near & ~cv2.morphologyEx(near, cv2.MORPH_OPEN, np.ones((k, k), np.uint8))).astype(bool)
        per_cell = np.bincount(self.cells[thin], minlength=self.count)[1:]
        wrong = self._wrong(now)
        empty = self._spread_of(now) < 0.2 * self.spread
        if wrong.any() and empty[wrong].mean() >= 0.6 and ((self.letter_count >= 4) & ~wrong)[1:].sum() >= 2:
            return False  # a part is covered, and the rest still says the same
        usual = self.letter_count[1:].sum() / max((self.letter_count[1:] >= 4).sum(), 1)
        if per_cell.sum() >= 0.25 * self.letter_count[1:].sum() and (per_cell >= 0.25 * usual).sum() >= 2:
            return True
        # New text that is only just being typed: the first character is there, in the same dialogue box
        around = difference(now, self.last)[self.cells == 0]
        varied = self._spread_of(now)
        # In front of a game's scenery everything varies, so there that says nothing about letters
        started = per_cell[:2].max(initial=0) >= 0.3 * usual or \
            varied[0] < 0.25 * np.median(self.spread[1:]) and (varied[1:3] >= 0.5 * self.spread[1:3]).any()
        if (around > NOTICEABLE).mean() < 0.15:
            return bool(started)
        # Over a moving picture: a long label of a menu may have been replaced by one with a single letter
        return bool(per_cell[:2].max(initial=0) >= 0.5 * usual)

    def is_complete(self, before, now, rect) -> bool:
        """Whether the text looks finished since it was read: its letters have the same color as then, so it isn't
        fading in, and no strokes in that color were added beside it. `before` and `now` show the wider area `rect`."""
        if before.shape != now.shape or not self.letters.any() or self.recolored or self.last.shape[:2] != self.letters.shape or \
                self.rect[0] < rect[0] or self.rect[1] < rect[1] or self.rect[2] > rect[2] or self.rect[3] > rect[3]:
            return False
        x, y = self.rect[0] + self.sway[0] - rect[0], self.rect[1] + self.sway[1] - rect[1]
        inside = now[max(0, y):y + self.letters.shape[0], max(0, x):x + self.letters.shape[1]]
        if inside.shape[:2] != self.letters.shape or \
                np.abs(np.median(inside[self.letters], axis=0) - np.median(self.first[self.letters], axis=0)).max() > NOTICEABLE:
            return False
        k = max(3, round(self.size * 0.3))

        def strokes(picture, x, y):
            near = self._in_letter_color(picture).astype(np.uint8)
            part = near[max(0, y):y + self.letters.shape[0], max(0, x):x + self.letters.shape[1]]
            part[self.cells > 0] = 0
            return np.count_nonzero(near & ~cv2.morphologyEx(near, cv2.MORPH_OPEN, np.ones((k, k), np.uint8)))
        usual = self.letter_count[1:].sum() / max((self.letter_count[1:] >= 4).sum(), 1)
        if self.strokes_before[0] is not before:  # asked again and again for a menu that may come back
            self.strokes_before = before, strokes(before, self.rect[0] - rect[0], self.rect[1] - rect[1])
        return strokes(now, x, y) - self.strokes_before[1] < 0.15 * usual

    def _wrong(self, now):
        """Which cells no longer show the same characters."""
        cells = self.cells
        # The letters kept their color, whatever happens behind them
        changed = (difference(now, self.first) > LETTER_CHANGE) & self.letters
        letters = np.bincount(cells[changed], minlength=self.count) <= 0.3 * self.letter_count
        letters &= self._like_letters(now) <= self.like_letters + 0.35  # not just an area in the letters' color
        # Or they have the same shape in other colors: highlighted, dimmed or fading
        gray = cv2.cvtColor(now, cv2.COLOR_BGR2GRAY).astype(np.float32)
        flat = cells.ravel()
        mean = np.bincount(flat, gray.ravel(), self.count) / self.sizes
        spread = self._spread_of(now, gray, mean)
        together = np.bincount(flat, (gray * self.gray).ravel(), self.count) / self.sizes - mean * self.mean
        shape = (np.abs(together) >= 0.85 * spread * self.spread) & (spread >= np.maximum(6, 0.12 * self.spread))
        self.recolored = letters[self.letter_count >= 4][1:].mean() < 0.5 if self.count > 2 else not letters[1:].all()
        wrong = ~(letters | shape)
        wrong[0] = False
        wrong[self.letter_count < 4] = False  # empty cells, such as spaces, say nothing
        return wrong

    def compare(self, frame):
        """SAME, KEPT, PARTLY or GONE."""
        if not _inside(self.rect, frame):
            return GONE
        now = cut(frame, self.rect)
        changed = difference(now, self.last) > NOTICEABLE
        if not changed.any():
            return SAME
        per_cell = np.bincount(self.cells[changed], minlength=self.count) / self.sizes
        if per_cell[0] <= 0.01 and per_cell[1:].max(initial=0) <= 0.06:
            return SAME
        wrong = self._wrong(now)
        if not wrong.any():
            self.last, self.sway = now.copy(), (0, 0)
            return KEPT
        sway = self._swayed(now)
        if sway:
            self.last, self.sway = now.copy(), sway
            return KEPT
        useful = max((self.letter_count[1:] >= 4).sum(), 1)
        around = (difference(now, self.first) > NOTICEABLE) & (self.cells == 0)
        if wrong.sum() <= max(1, useful * 0.5) < useful and around.sum() <= 0.02 * self.sizes[0] and \
                (self._spread_of(now)[wrong] >= 0.4 * self.spread[wrong]).all():  # other characters, not a cover
            return PARTLY
        return GONE

    def differs(self, frame) -> bool:
        """Whether something else is there now. Like `compare`, but it remembers nothing."""
        if not _inside(self.rect, frame):
            return True
        now = cut(frame, self.rect)
        return bool(self._wrong(now).any() and not self._swayed(now))

    def is_clearly_gone(self, frame) -> bool:
        """A quick answer from every third pixel, for a whole page of long texts: nearly no letter has its color any more, and
        nothing of their shapes is left in other colors either. `compare` takes ten times as long, but is exact."""
        if not _inside(self.rect, frame):
            return True
        now, first, letters = cut(frame, self.rect)[::3, ::3], self.first[::3, ::3], self.letters[::3, ::3]
        if np.count_nonzero(letters) < 20 or self.sway != (0, 0):
            return False
        if float((difference(now, first)[letters] > LETTER_CHANGE).mean()) < 0.7:
            return False
        a, b = (cv2.cvtColor(np.ascontiguousarray(v[..., :3]), cv2.COLOR_BGR2GRAY).astype(np.float32) for v in (now, first))
        a, b = a - a.mean(), b - b.mean()
        return abs(float((a * b).sum())) < 0.4 * float(np.sqrt((a * a).sum() * (b * b).sum())) + 1e-6

    def character_changed(self, frame) -> bool:
        """Whether a character or two look a little different while the rest is exactly as it was, like a 6 that
        became an 8. Too little to notice by itself, but enough to believe the OCR when it reads another number."""
        useful = self.letter_count >= 4
        useful[0] = False
        if not _inside(self.rect, frame) or useful.sum() < 3:
            return False
        changed = (difference(cut(frame, self.rect), self.first) > LETTER_CHANGE) & self.letters
        share = np.bincount(self.cells[changed], minlength=self.count)[useful] / self.letter_count[useful]
        return bool(share.max() > 0.08 and np.median(share) < 0.05)

    def _swayed(self, now):
        """How far the same text is from where it was, if that is only a little. Otherwise None."""
        reach = max(STEP, round(self.size * SWAY) - 1)

        def is_there(dx, dy):
            if not (dx or dy):
                return False
            back = cv2.warpAffine(now, np.float32([[1, 0, -dx], [0, 1, -dy]]), (now.shape[1], now.shape[0]),
                                  borderMode=cv2.BORDER_REPLICATE)
            return not self._wrong(back).any()
        if is_there(*self.sway):  # still where it was at the last look
            return self.sway
        if self.letters.any():  # by the color of the letters: what glows or moves around them doesn't matter
            near = self._in_letter_color(now).astype(np.float32)
            found = cv2.matchTemplate(cv2.copyMakeBorder(near, reach, reach, reach, reach, cv2.BORDER_CONSTANT),
                                      self.letters.astype(np.float32), cv2.TM_CCORR)
            _, best, _, at = cv2.minMaxLoc(found)
            shift = at[0] - reach, at[1] - reach
            if best >= 0.5 * self.letters.sum() and is_there(*shift):
                return shift
        gray = cv2.cvtColor(now, cv2.COLOR_BGR2GRAY)
        x, y = self.sample_at
        h, w = self.sample.shape
        x0, y0 = max(0, x - reach), max(0, y - reach)
        near = gray[y0:y + h + reach, x0:x + w + reach]
        _, best, _, at = cv2.minMaxLoc(cv2.matchTemplate(near, self.sample, cv2.TM_CCOEFF_NORMED))
        shift = at[0] + x0 - x, at[1] + y0 - y
        return shift if best >= 0.8 and is_there(*shift) else None

    def scrolled(self, frame, before):
        """Whether what is in the text's place now was somewhere above, below or beside it a moment ago, and if so
        how far it moved. New text in a dialogue box or subtitle was nowhere before."""
        x0, y0, x1, y1 = self.rect
        if not _inside(self.rect, frame) or before is None or before.shape != frame.shape:
            return None
        x1, y1 = min(x1, x0 + LONGEST_SAMPLE), min(y1, y0 + LONGEST_SAMPLE)
        now = cv2.cvtColor(frame[y0:y1, x0:x1], cv2.COLOR_BGRA2GRAY)
        if now.std() < 6 or float((difference(cut(before, (x0, y0, x1, y1)), cut(frame, (x0, y0, x1, y1)))
                                   > NOTICEABLE).mean()) < 0.01:
            return None  # nothing to recognize, or it is where it was
        height, width = frame.shape[:2]
        for left, top, right, bottom in ((x0, 0, x1, height), (0, y0, width, y1)):
            strip = cv2.cvtColor(before[top:bottom, left:right], cv2.COLOR_BGRA2GRAY)
            _, best, _, at = cv2.minMaxLoc(cv2.matchTemplate(strip, now, cv2.TM_CCOEFF_NORMED))
            shift = x0 - at[0] - left, y0 - at[1] - top
            if best >= 0.95 and max(map(abs, shift)) > STEP:
                return shift
        return None

    def is_at(self, frame, dx, dy) -> bool:
        """Whether the whole text is visible this far from where it was, or almost there while it sways."""
        rect = shifted(self.rect, dx, dy)
        if not _inside(rect, frame):
            return False
        now = cut(frame, rect)
        if self._wrong(now).any():
            return self._swayed(now) is not None
        return self.recolored or not self._is_cut(now)

    def sways(self, frame) -> bool:
        """Whether it is there, but not exactly in its place."""
        if not _inside(self.rect, frame):
            return False
        now = cut(frame, self.rect)
        return bool(self._wrong(now).any() and self._swayed(now))

    def _is_cut(self, now) -> bool:
        """Whether the edge of a window still covers the upper or lower quarter of the letters. That is too little for
        _wrong, which has to accept pictures that move behind the letters."""
        near = np.abs(now.astype(np.int16) - self.color.astype(np.int16)).max(axis=2) <= LETTER_CHANGE
        changed = difference(now, self.first) > LETTER_CHANGE
        for x0, y0, x1, y1 in self.lines:
            for first in (True, False):
                a, b = (x0, x1) if self.vertical else (y0, y1)
                rows = np.flatnonzero(self.letters[y0:y1, x0:x1].any(axis=0 if self.vertical else 1))
                if len(rows) < 8:
                    continue
                a, b = a + rows[0], a + rows[-1] + 1
                part = max(2, round((b - a) / 4))
                a, b = (a, a + part) if first else (b - part, b)
                area = np.s_[y0:y1, a:b] if self.vertical else np.s_[a:b, x0:x1]
                letters = self.letters[area]
                if letters.sum() < 12 or letters.all():
                    continue
                if changed[area][letters].mean() > 0.7 or \
                        near[area][~letters].mean() > 0.8 and changed[area][~letters].mean() > 0.6:
                    return True
        return False

    def is_exactly(self, frame, before, rect) -> bool:
        """Whether this very text is there again: every letter the same, and no stroke more, neither in it nor beside
        it. Much stricter than is_at, because nobody reads it again before its translation is shown. `before` is what
        the wider area `rect` looked like."""
        if not _inside(rect, frame) or not _inside(self.rect, frame) or not self.letters.any():
            return False
        now = cut(frame, self.rect)
        useful = self.letter_count >= 4
        useful[0] = False
        changed = (difference(now, self.first) > LETTER_CHANGE) & self.letters
        if not useful.any() or (np.bincount(self.cells[changed], minlength=self.count)[useful] > SLIP * self.letter_count[useful]).any():
            return False
        if (self._like_letters(now) > self.like_letters + SLIP)[useful].any():
            return False
        sway, recolored, self.sway, self.recolored = self.sway, self.recolored, (0, 0), False
        complete = self.is_complete(before, cut(frame, rect), rect)
        self.sway, self.recolored = sway, recolored
        return complete

    def is_back(self, frame, before, rect) -> bool:
        """The same for a text that sways over a moving picture, so it is never exactly as it was. Only to be believed when
        several texts of a menu say so together."""
        reach = max(STEP, round(self.size * SWAY) - 1)
        wide = clip((self.rect[0] - reach, self.rect[1] - reach, self.rect[2] + reach, self.rect[3] + reach), frame)
        h, w = self.letters.shape
        if not _inside(rect, frame) or not self.letters.any() or wide[2] - wide[0] < w or wide[3] - wide[1] < h:
            return False
        near = self._in_letter_color(cut(frame, wide)).astype(np.float32)
        _, best, _, at = cv2.minMaxLoc(cv2.matchTemplate(near, self.letters.astype(np.float32), cv2.TM_CCORR))
        # Measured on a menu that sways by parts of a pixel: the same label has at least 69% of its letters in place and at
        # most 41% changed in one character. For another label it is at most 51%, and at least 57%
        if best < 0.62 * self.letters.sum():
            return False
        shift = wide[0] + at[0] - self.rect[0], wide[1] + at[1] - self.rect[1]
        now = cut(frame, shifted(self.rect, *shift))
        useful = self.letter_count >= 4
        useful[0] = False
        changed = (difference(now, self.first) > LETTER_CHANGE) & self.letters
        if not useful.any() or (np.bincount(self.cells[changed], minlength=self.count)[useful] > 0.48 * self.letter_count[useful]).any() or \
                (self._like_letters(now) > self.like_letters + 0.15)[useful].any():
            return False
        sway, recolored, self.sway, self.recolored = self.sway, self.recolored, shift, False
        complete = self.is_complete(before, cut(frame, rect), rect)
        self.sway, self.recolored = sway, recolored
        return complete

    def is_cut_by(self, frame, window, dx, dy, moving=False) -> bool:
        """Whether the letters under this part of a window aren't there any more."""
        x0, y0, x1, y1 = self.rect
        a, b, c, d = max(window[0] - dx, x0), max(window[1] - dy, y0), min(window[2] - dx, x1), min(window[3] - dy, y1)
        if a >= c or b >= d or self.letters is None:
            return False
        letters = self.letters[b - y0:d - y0, a - x0:c - x0]
        now = cut(frame, (a + dx, b + dy, c + dx, d + dy))
        if np.count_nonzero(letters) < 4 or now.shape[:2] != letters.shape:
            return False
        return moving or float((difference(self.first[b - y0:d - y0, a - x0:c - x0], now) > NOTICEABLE).mean()) > 0.7

    def packed(self):
        """A smaller copy, to remember what the text looked like. Only is_exactly and is_back work with it."""
        small = copy.copy(self)
        small.last, small.gray, small.strokes_before = self.first, None, (None, 0)
        small.cells = self.cells.astype(np.min_scalar_type(self.count))
        return small

    def unpacked(self):
        """A copy of a packed one that can do everything again."""
        whole = copy.copy(self)
        whole.cells = self.cells.astype(np.int32)
        whole.gray = cv2.cvtColor(self.first, cv2.COLOR_BGR2GRAY).astype(np.float32)
        return whole

    def move(self, frame, dx, dy):
        self.rect = shifted(self.rect, dx, dy)
        self.last, self.sway = cut(frame, self.rect).copy(), (0, 0)

    def find(self, gray, half=None):
        """Look for the text elsewhere. Returns how far it moved, or None. `gray` is the whole screenshot, and
        `half` the same at half size: with it, the whole screen is searched instead of straight up and down."""
        h, w = self.sample.shape
        x, y = self.rect[0] + self.sample_at[0], self.rect[1] + self.sample_at[1]
        if h < 6 or w < 6 or self.sample.std() < 6:
            return None
        if half is None:
            places = [(max(0, x - STEP), 0, min(gray.shape[1], x + w + STEP), gray.shape[0]),
                      (0, max(0, y - STEP), gray.shape[1], min(gray.shape[0], y + h + STEP))]
        else:
            small = cv2.resize(self.sample, (w // 2, h // 2), interpolation=cv2.INTER_AREA)
            if small.shape[0] > half.shape[0] or small.shape[1] > half.shape[1]:
                return None
            _, best, _, at = cv2.minMaxLoc(cv2.matchTemplate(half, small, cv2.TM_CCOEFF_NORMED))
            if best < 0.6:
                return None
            ax, ay = at[0] * 2, at[1] * 2
            places = [(max(0, ax - 4), max(0, ay - 4), min(gray.shape[1], ax + w + 5), min(gray.shape[0], ay + h + 5))]
        for x0, y0, x1, y1 in places:
            if x1 - x0 < w or y1 - y0 < h:
                continue
            _, best, _, at = cv2.minMaxLoc(cv2.matchTemplate(gray[y0:y1, x0:x1], self.sample, cv2.TM_CCOEFF_NORMED))
            if best >= 0.9:
                return at[0] + x0 - x, at[1] + y0 - y
        return None
