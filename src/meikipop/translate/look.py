# meikipop/translate/look.py
"""Works out what a piece of on-screen text looks like, so its translation can blend in.

read_look() gets the screenshot and the text's lines and finds the text color, size and alignment,
what is behind the text, and how much empty space there is around it. Everything is in screenshot pixels.

There are two kinds of background:
  - plain (menus, web pages, dialogue boxes): one color covers the original text without a visible edge.
  - busy (video, scenery, gradients): a soft, blurred copy of what is around the letters covers them.
"""
import statistics
from dataclasses import dataclass, field, replace
from typing import Optional

import cv2
import numpy as np

LARGE = 36         # pixels. Letters of this size are a title, or a word in the middle of the picture
BOLD = 0.1              # strokes this thick, compared to the size. Regular Chinese, Japanese and Korean fonts have up to 0.09, bold ones 0.09 to 0.12
PLAIN_TOLERANCE = 7     # color difference (0-255) that still counts as the same plain background
PLAIN_SHARE = 0.72      # how much of the surroundings must have that color
MIN_CONTRAST = 4.5      # below this the original text color would be hard to read
ALIKE_COLOR = 60        # texts whose colors differ less than this were meant to have the same one
ALIKE_OVER_PICTURES = 85  # the same over a moving picture or a light, where a color can't be read exactly
SAME_COLOR = 28         # smaller differences than this are not worth redrawing for
SAME_BACKGROUND = 7     # the same, for the average difference of a blurred background
EDGE_SEEN = 5           # a step of this much along a whole side of a cover can be seen
UNKNOWN_STROKE = 14     # what differs this much from the guess behind a text may be a stroke of a letter
SAME_MOVING = 1         # the same while it moves: small steps look smoother


@dataclass
class Look:
    lines: list                 # the original lines: (left, top, right, bottom)
    size: float                 # height of a character
    color: tuple                # RGB of the letters
    background: tuple           # RGB behind the letters (the average if it's busy)
    glow: bool = False         # the outline isn't in the original. It only makes the text readable, so it is drawn softly
    measured: tuple = ()       # the color of the original letters, whatever is shown
    align: str = ""             # left, center or right, once set_alignment() has decided
    room: tuple = (0, 0, 0, 0)  # the area the translation may use: left, top, right, bottom
    vertical: bool = False
    outline: Optional[tuple] = None  # RGB of a thin line around the letters
    patch: Optional[np.ndarray] = field(default=None, repr=False)  # RGBA cover, only for busy backgrounds
    patch_at: tuple = (0, 0)
    own_color: tuple = ()       # the color it had at first, if it had to change to stay readable
    found: list = field(default_factory=list, repr=False)  # the lines exactly as the OCR gave them
    covers: list = field(default_factory=list, repr=False)  # what to paint over on a plain background
    letters: Optional[np.ndarray] = field(default=None, repr=False)  # which pixels are letters, for watch.py
    letters_at: tuple = (0, 0)
    shape: tuple = ()           # the cover keeps this shape: it was an even one until a shadow fell on it
    ink: tuple = ()             # exactly where the letters are, without outline and glow: left, top, right, bottom
    slant: float = 0.0          # how far the letters lean to the right, as a part of their height
    bold: bool = False

    @property
    def box(self):
        return union(self.lines)

    @property
    def pad(self):
        """How far the cover reaches past the letters: enough for soft edges, outlines and shadows."""
        return cover_pad(self.size)


def cover_pad(size):
    return max(2, round(size * 0.12))


def union(rects):
    return (min(r[0] for r in rects), min(r[1] for r in rects), max(r[2] for r in rects), max(r[3] for r in rects))


def text_lines(paragraph, width, height):
    """The paragraph's lines in pixels, and the height of its characters.

    OCR engines only give a box for the whole paragraph and one for each character, so a new line starts
    where the next character isn't beside (or, in vertical text, below) the previous one."""
    vertical = bool(paragraph.is_vertical)

    def pixels(box):
        w, h = box.width * width, box.height * height
        x, y = box.center_x * width - w / 2, box.center_y * height - h / 2
        return x, y, x + w, y + h

    groups = []
    for word in paragraph.words or []:
        r = pixels(word.box)
        if r[2] - r[0] < 1 or r[3] - r[1] < 1:
            continue
        if groups:
            line = union(groups[-1])
            a, b = (0, 2) if vertical else (1, 3)       # across the line
            c = 1 if vertical else 0                    # along the line
            shared = min(line[b], r[b]) - max(line[a], r[a])
            # Beside it, and not back at the start of a line. The dots of "..." are sometimes in the wrong order
            if shared > 0.3 * min(line[b] - line[a], r[b] - r[a]) and r[c] >= groups[-1][-1][c] - max(2, 0.4 * (line[b] - line[a])):
                groups[-1].append(r)
                continue
        groups.append([r])
    if not vertical:
        # A piece at the same height as another line is no new line, such as when a dot of "..." is a few pixels too far back.
        # Nor is a dot that lies a pixel below its line
        lines = groups[:1]
        for g in groups[1:]:
            x0, c, x1, d = union(g)
            for i in reversed(range(len(lines))):
                _, a, _, b = union(lines[i])
                speck = max(x1 - x0, d - c) < 0.35 * (b - a) and min(b, d) - max(a, c) > -0.15 * (b - a)
                if speck or min(b, d) - max(a, c) > 0.6 * min(b - a, d - c):
                    lines[i] = sorted(lines[i] + g)
                    break
            else:
                lines.append(g)
        groups = lines
    if not groups:
        whole = pixels(paragraph.box)
        return [tuple(round(v) for v in whole)], float(min(whole[2] - whole[0], whole[3] - whole[1])), vertical

    lines, sizes = [], []
    for g in groups:
        line = union(g)
        thickness = line[2] - line[0] if vertical else line[3] - line[1]
        # Chinese, Japanese and Korean characters all take up the same square, so the distance
        # between them is a better measure than the height, which depends on the characters
        i = 1 if vertical else 0
        steps = [(b[i] + b[i + 2] - a[i] - a[i + 2]) / 2 for a, b in zip(g, g[1:])]
        step = statistics.median(steps) if len(steps) >= 2 else 0
        sizes.append((step if 0.85 * thickness < step < 1.35 * thickness else thickness * 1.05, len(g)))
        lines.append((int(line[0]), int(line[1]), int(np.ceil(line[2])), int(np.ceil(line[3]))))
    total = sum(n for _, n in sizes)
    return lines, float(max(s for s, n in sizes if n >= total / len(sizes) / 2)), vertical


def _luminance(color):
    c = np.asarray(color, dtype=float) / 255
    c = np.where(c <= 0.03928, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    return float(c @ (0.2126, 0.7152, 0.0722))


def contrast(a, b):
    """How well two colors can be told apart: 1 (not at all) to 21 (black on white)."""
    a, b = _luminance(a), _luminance(b)
    return (max(a, b) + 0.05) / (min(a, b) + 0.05)


def black_or_white(behind):
    return (0, 0, 0) if contrast((0, 0, 0), behind) > contrast((255, 255, 255), behind) else (255, 255, 255)


def _color(pixels):
    return tuple(int(v) for v in np.median(pixels, axis=0))


def _difference(pixels, color):
    """How far each pixel is from this color. For 36 labels this runs hundreds of times, so it stays in bytes and in OpenCV."""
    shape = pixels.shape[:-1]
    if not pixels.size:
        return np.zeros(shape, np.uint8)
    away = cv2.absdiff(pixels if pixels.ndim == 3 else pixels.reshape(-1, 1, 3), (*(float(int(v)) for v in color), 0.0))
    reds, greens, blues = cv2.split(away)
    return cv2.max(cv2.max(reds, greens), blues).reshape(shape)


def _largest(rgb):
    """The largest of the three color values. Much faster than .max(axis=-1)."""
    return np.maximum(np.maximum(rgb[..., 0], rgb[..., 1]), rgb[..., 2])


def _letter_colors(crop, inside, around, background, plain):
    """Find the colors that the letters have and their surroundings don't.
    Returns the letter color, the outline color (or None) and a mask of all letter pixels."""
    places = np.flatnonzero(inside)
    sample = crop.reshape(-1, 3)[places[::max(1, len(places) // 3000)]].astype(np.float32)
    count = min(5, len(sample))
    cv2.setRNGSeed(1)  # the same picture must always give the same colors
    _, _, centers = cv2.kmeans(sample, count, None, (3, 12, 2.0), 3, cv2.KMEANS_PP_CENTERS)  # one try sometimes takes orange letters for the sand behind them
    # The nearest color for each pixel: |p - c|^2 = |p|^2 - 2pc + |c|^2, and |p|^2 is the same for every c
    away = cv2.transform(crop.astype(np.float32), np.hstack([-2 * centers, (centers ** 2).sum(axis=1, keepdims=True)]))
    labels = cv2.reduceArgMin(away.reshape(-1, count), 1).reshape(crop.shape[:2]).astype(np.uint8)

    def shares(where):
        return cv2.calcHist([labels], [0], where.astype(np.uint8), [count], [0, count]).ravel() / max(np.count_nonzero(where), 1)
    share_inside, share_around = shares(inside), shares(around)
    extra = share_inside - share_around
    letters = [i for i in range(count) if extra[i] > 0.03 and
               (not plain or np.abs(centers[i] - background).max() > 30)]
    if not letters:
        return None, None, np.zeros(inside.shape, bool)
    # The color of a small button goes on right beside the letters, even if most of the surroundings are not the button any more
    mark = inside.astype(np.uint8)
    edge = shares((cv2.dilate(mark, np.ones((7, 7), np.uint8)) & ~cv2.dilate(mark, np.ones((3, 3), np.uint8)) & 1).astype(bool))
    if not plain and len(letters) > 1:
        others = [i for i in letters if edge[i] <= max(0.3, 0.9 * share_inside[i])]
        if others and max(extra[i] for i in others) > 0.08:
            letters = others
    likely = letters
    if not plain:  # a button gets darker toward its middle, and only the text has that color around it
        behind = [i for i in range(count) if edge[i] > 0.3]
        likely = [i for i in letters if all(np.abs(centers[i] - centers[k]).max() > 45 for k in behind)]
        likely = likely if sum(extra[i] for i in likely) > 0.05 else letters
    own = np.zeros(256, np.uint8)
    own[letters] = 1
    mask = cv2.LUT(labels, own).astype(bool) & inside
    # Orange letters in front of an orange road: the color alone says nothing, but in the text's box it has a dark edge all around it
    framed = None
    if not plain and np.count_nonzero(inside) < 60000:
        pairs = {(i, k): _enclosed(labels, i, k, inside) for k in letters for i in range(count)
                 if i not in letters and share_inside[i] > 0.1 and contrast(centers[i], centers[k]) > 4}
        framed = max(pairs, key=pairs.get, default=None)
        framed = framed if framed and pairs[framed] > 0.6 and _are_letters(labels == framed[0], inside) and \
            1.2 * _thickness(labels == framed[1], inside) < _thickness(labels == framed[0], inside) else None
        if framed:
            letters = likely = list(framed)
            own[:] = 0
            own[letters] = 1
            mask = cv2.LUT(labels, own).astype(bool) & inside
    # An outline lies around the letter, so the letter's own color is the one deepest inside
    depth = cv2.distanceTransform(mask.astype(np.uint8), cv2.DIST_L2, 3)
    biggest = max(extra[i] for i in likely)
    main = [i for i in likely if extra[i] >= 0.3 * biggest]
    if not plain and len(main) > 1:  # such as the sand below a word: it reaches into the box, but it goes on outside
        ending = [i for i in main if not _goes_on_outside(labels == i, inside)]
        main = ending or main
    # Soft edges look a lot like the background, so colors far from it count more
    depths = {i: cv2.mean(depth, (mask & (labels == i)).astype(np.uint8))[0] *
              min(np.abs(centers[i] - background).max(), 100) for i in main}
    if framed:
        main, depths = list(framed), dict.fromkeys(framed, 0) | {framed[0]: 1}
    fill = max(main, key=depths.get)
    if not plain and len(main) > 2:  # something behind the letters may have a color of its own, but no outline all around it
        pairs = {(i, k): _enclosed(labels, i, k, inside) + _enclosed(labels, k, i, inside)
                 for i in main for k in main if i < k and contrast(centers[i], centers[k]) > 4}
        pair = max(pairs, key=pairs.get, default=(fill,))
        if fill not in pair and pairs[pair] > 0.95 and max((v for p, v in pairs.items() if fill in p), default=0) < 0.6 * pairs[pair]:
            fill = max(pair, key=depths.get)
    for i in main if not framed else ():  # thin letters: what seemed to be their color may only be the soft edge between the real one and the background
        line, strong = centers[i] - background, np.abs(centers[i] - background).max()
        if strong > 1.25 * np.abs(centers[fill] - background).max():
            t = np.clip((centers[fill] - background) @ line / max(line @ line, 1), 0, 1)
            deeper = [cv2.mean(depth, (mask & (labels == k)).astype(np.uint8))[0] for k in (fill, i)]
            if np.abs(centers[fill] - (background + t * line)).max() < 25 and deeper[0] < 1.25 * deeper[1]:
                fill = i
    chosen = mask & (labels == fill)
    fill_pixels = crop[chosen]
    if plain:  # thin letters are mostly soft edges: the pixels furthest from the background are the real color
        away = _difference(fill_pixels, background)
        fill_pixels = fill_pixels[away >= np.percentile(away, 70)]
    else:
        deep = depth[chosen]
        fill_pixels = fill_pixels[deep >= np.percentile(deep, 60)]
    color = _color(fill_pixels)

    outline = None
    for i in sorted(main, key=lambda i: contrast(centers[i], color)):  # the clearest one last: brown between orange and black is no edge
        # Soft edges are a mix of the letter and the background. An outline has a color of its own.
        line = np.asarray(color, float) - background
        t = np.clip((centers[i] - background) @ line / max(line @ line, 1), 0, 1)
        own_color = np.abs(centers[i] - (background + t * line)).max() > 45
        if i != fill and own_color and contrast(centers[i], color) > 2.5:
            outline = _color(crop[mask & (labels == i)])
    if outline is not None:
        body = chosen.astype(np.uint8)
        if not plain:  # letters that go from yellow to orange have several colors, and the edge lies around all of them
            for i in main:
                if contrast(centers[i], outline) > 4 and np.abs(centers[i] - background).max() > 45:
                    body |= (mask & (labels == i)).astype(np.uint8)
        near = cv2.dilate(body, _square(2)) & (cv2.dilate(body, _square(1)) == 0)
        beside, beyond = (float((_difference(crop[where], outline) <= 60).mean()) if where.any() else 0.0 for where in (near > 0, around))
        if beside < 0.5 or beyond > 0.6:
            outline = None  # it isn't all around the letters, or it is what is behind them
    if outline is None and not plain:  # a black edge in front of something dark: what is behind has nearly its color, but it is all around the letters
        for i in letters:
            if i != fill and share_around[i] < 0.3 and contrast(centers[i], color) > 4 and _enclosed(labels, fill, i, inside) > 0.6:
                outline = _color(crop[mask & (labels == i)])
    if not plain:  # thin letters are partly mixed with what is around them, which would make white look gray
        away = _difference(crop[chosen], background if outline is None else outline)
        color = _color(crop[chosen][away >= np.percentile(away, 85)])
        # A lighter shape in the picture behind the text. A glow is as pale, but it lies around every stroke
        around_strokes = cv2.dilate(chosen.astype(np.uint8), _square(3)) & (cv2.dilate(chosen.astype(np.uint8), _square(1)) == 0)
        for i in letters:
            is_behind = np.abs(centers[i] - background).max() <= 45 < np.abs(centers[i] - color).max()
            # Nor are the shades of a button around black letters without an edge
            if i != fill and (is_behind or outline is None and contrast(color, background) > 4 and contrast(centers[i], color) > 4):
                pale = labels == i
                if around_strokes.any() and float(pale[around_strokes > 0].mean()) < 0.5:
                    mask = mask & ~pale
    return color, outline, mask


def _thickness(where, inside) -> float:
    own = (where & inside).astype(np.uint8)
    return cv2.mean(cv2.distanceTransform(own, cv2.DIST_L2, 3), own)[0]


def _are_letters(where, inside) -> bool:
    """Whether these pixels are pieces that aren't much wider than one line of text is tall. What is behind the text is larger."""
    rows = np.flatnonzero(inside.any(axis=1))
    if rows[-1] - rows[0] >= len(rows):
        return False  # several lines
    _, _, stats, _ = cv2.connectedComponentsWithStats((where & inside).astype(np.uint8), connectivity=4)
    small = stats[1:, 2] <= 1.4 * len(rows)
    return stats[1:, 4][small].sum() > 0.9 * stats[1:, 4].sum() and not _goes_on_outside(where, inside)


def _goes_on_outside(where, inside) -> bool:
    """Whether most of these pixels inside of the text's box belong to areas that are at least as large outside of it."""
    count, areas = cv2.connectedComponents(where.astype(np.uint8), connectivity=4)
    within = np.bincount(areas[inside], minlength=count)
    outside = np.bincount(areas[~inside], minlength=count)
    within[0] = 0
    return within[outside >= np.maximum(within, 1)].sum() > 0.5 * max(within.sum(), 1)


def _enclosed(labels, color, outline, inside) -> float:
    """How much of what lies around this color is the other one, a step away from its soft edge. Letters and their outline lie
    around each other."""
    own = ((labels == color) & inside).astype(np.uint8)
    ring = (cv2.dilate(own, np.ones((7, 7), np.uint8)) & ~cv2.dilate(own, np.ones((3, 3), np.uint8)) & 1).astype(bool) & inside
    return float((labels[ring] == outline).mean()) if np.count_nonzero(ring) > 20 else 0.0


def _ink(crop, lines, letters, color, outline, background, size):
    """The box of the letters themselves (the OCR's boxes are several pixels off in a game's fonts), how much they lean, and
    whether they are bold. `lines` lie in the crop."""
    away = _difference(crop, color)
    fill, wide = away <= 75, None
    if outline is not None:
        fill = fill & (away < _difference(crop, outline))
    grow, boxes, slants, depths = max(2, round(size * 0.2)), [], [], []
    for a, b, c, d in lines:
        x0, y0, x1, y1 = max(0, a - grow), max(0, b - grow), min(crop.shape[1], c + grow), min(crop.shape[0], d + grow)

        sparks = set()  # where one was: the OCR's box is too large there

        def find(mask, share):
            part = mask[y0:y1, x0:x1].astype(np.uint8)
            count, labels, stats, _ = cv2.connectedComponentsWithStats(part, connectivity=8)
            known = np.bincount(labels[letters[y0:y1, x0:x1] & (part > 0)], minlength=count)
            inside = (stats[:, 0] > 0) & (stats[:, 1] > 0) & (stats[:, 0] + stats[:, 2] < x1 - x0) & (stats[:, 1] + stats[:, 3] < y1 - y0)
            own = (known > share * stats[:, 4]) & inside & (stats[:, 4] >= max(3, 0.004 * size * size))
            own[0] = False
            sparks.update(_drop_specks(own, stats, size))
            ours = own[labels]
            rows, columns = np.flatnonzero(ours.any(axis=1)), np.flatnonzero(ours.any(axis=0))
            return (x0 + columns[0], y0 + rows[0], x0 + columns[-1] + 1, y0 + rows[-1] + 1) if len(rows) else None, ours
        found, ours = find(fill, 0.3)
        if (not found or max(found[1] - b, d - found[3], found[0] - a, c - found[2]) > 0.1 * size):
            if wide is None:  # letters that go from yellow to orange, for example
                wide = fill | (away < 0.8 * _difference(crop, outline if outline is not None else background))
            more, all_ours = find(wide, 0.3)  # only a part of each letter has that color
            if more and (not found or all(m <= f for m, f in zip(more[:2], found[:2])) and all(m >= f for m, f in zip(more[2:], found[2:]))):
                fades = found and max(found[1] - more[1], more[3] - found[3]) > 0.08 * size  # and its darkest end is still missing
                found = (min(more[0], (more[0] + a) // 2), min(more[1], b), max(more[2], (more[2] + c) // 2), max(more[3], d)) if fades else more
                ours = all_ours
        if not found:
            boxes.append((a, b, c, d))
            continue
        if outline is not None and len(lines) == 1 and size >= LARGE:
            right = _end_of_the_last_one(fill, _difference(crop, outline) <= 75, found, size)
            if right > found[2]:
                found, c = (*found[:2], right, found[3]), right
        rows, columns = np.flatnonzero(ours.any(axis=1)), np.flatnonzero(ours.any(axis=0))
        # The OCR's box is often too wide, but a side that is far inside it means that a letter has another color
        inner = round(size * 0.45), size if 1 in sparks else grow, round(size * 0.45), size if 3 in sparks else grow
        boxes.append(tuple(int(f) if abs(f - o) <= near else o for f, o, near in zip(found, (a, b, c, d), inner)))
        outlines = cv2.findContours(ours.astype(np.uint8), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)[0]
        around = sum(cv2.arcLength(o, True) for o in outlines)
        depths.append(2 * int(ours.sum()) / max(around, 1) / max(size, (rows[-1] - rows[0]) / 0.95))  # how thick the strokes are
        slants.append((_lean(ours), len(columns)))
    slant = max(slants, key=lambda s: s[1])[0] if slants else 0.0
    return boxes, slant, bool(depths) and statistics.median(depths) > BOLD


def _end_of_the_last_one(fill, edges, found, size) -> int:
    """The OCR often misses a wide "！" behind a large text. If one more character of the same color and outline stands right
    beside the others, it belongs to them: the text would not be centered without it."""
    _, b, c, d = found
    x1, reach = min(fill.shape[1], c + round(1.2 * size)), round(0.9 * size)
    if x1 - c < 4:
        return c
    y0, y1 = max(0, b - 2), min(fill.shape[0], d + 2)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(fill[y0:y1, c:x1].astype(np.uint8), connectivity=8)
    right, tall = c, 0
    for i in range(1, count):
        x, y, w, h, n = stats[i]
        if n < 0.01 * size * size or x > reach or x + w >= x1 - c or y == 0 or y + h >= y1 - y0:
            continue
        piece = (labels == i).astype(np.uint8)
        around = (cv2.dilate(piece, np.ones((3, 3), np.uint8), iterations=2) > 0) & (cv2.dilate(piece, np.ones((3, 3), np.uint8)) == 0)
        if edges[y0:y1, c:x1][around].mean() > 0.7:
            right, tall = max(right, c + x + w), max(tall, h)
    return int(right) if tall >= 0.45 * (d - b) else c


def _drop_specks(own, stats, size):
    """A spark that drifts past above or below the letters isn't a part of them. `own` says which of the pieces are.
    Returns the sides where there was one: 1 for the top, 3 for the bottom."""
    sides = set()
    for _ in range(3):
        pieces = np.flatnonzero(own)
        if len(pieces) < 4:
            break
        tops, bottoms = stats[pieces, 1], stats[pieces, 1] + stats[pieces, 3]
        for side, order, out in ((1, np.argsort(tops), lambda i, k: tops[k] - tops[i]),
                                 (3, np.argsort(-bottoms), lambda i, k: bottoms[i] - bottoms[k])):
            first, second = order[:2]
            beyond, (wide, tall) = out(first, second), stats[pieces[first], 2:4]
            if beyond > 0.1 * size and max(wide, tall) < (0.6 if beyond > tall else 0.5) * size:
                own[pieces[first]] = False
                sides.add(side)
                break
        else:
            break
    return sides


def _lean(letters) -> float:
    """How much the letters have to be pushed back until their upright strokes stand straight."""
    y, x = np.nonzero(letters)
    if len(x) < 40:
        return 0.0
    if len(x) > 6000:
        y, x = y[::len(y) // 6000 + 1], x[::len(x) // 6000 + 1]

    rows = np.arange(letters.shape[0])

    def straight(s):
        columns = np.bincount(x + (s * rows + 40).astype(int)[y]).astype(float)
        return float((np.diff(columns) ** 2).sum())
    steps = np.arange(0, 0.42, 0.03)
    scores = [straight(s) for s in steps]
    best = int(np.argmax(scores))
    return float(steps[best]) if steps[best] >= 0.09 and scores[best] > 1.12 * scores[0] else 0.0


def _square(reach):
    return np.ones((2 * reach + 1, 2 * reach + 1), np.uint8)


def _behind(crop, letters, size):
    """What is behind the letters, guessed from the pixels around them and blurred. This runs for every translation at
    every look while a game moves behind it, so it has to be quick: a blurred picture needs few pixels."""
    keep = 255 - cv2.dilate(letters.astype(np.uint8) * 255, _square(max(1, round(size * 0.07))))
    scale = min(1.0, 8 / size)
    height, width = crop.shape[:2]
    small = max(2, round(width * scale)), max(2, round(height * scale))
    picture = np.dstack([cv2.resize(cv2.bitwise_and(crop, crop, mask=keep), small, interpolation=cv2.INTER_AREA),
                         cv2.resize(keep, small, interpolation=cv2.INTER_AREA)]).astype(np.float32)
    s = size * scale
    total = cv2.GaussianBlur(picture, (0, 0), max(0.3 * s, 0.6))
    tiny = cv2.resize(picture, (max(1, small[0] // 4), max(1, small[1] // 4)), interpolation=cv2.INTER_AREA)
    far = 0.02 * cv2.GaussianBlur(tiny, (0, 0), max(s / 4, 0.6)) + 0.0005 * cv2.GaussianBlur(tiny, (0, 0), max(0.75 * s, 0.6))
    total += cv2.resize(far, small, interpolation=cv2.INTER_LINEAR)  # far pixels only count where none are near
    behind = np.clip(total[..., :3] / np.maximum(total[..., 3:] / 255, 1e-6), 0, 255).astype(np.uint8)
    return cv2.resize(behind, (width, height), interpolation=cv2.INTER_CUBIC)


def _frame_lines(crop, behind, letters, inside, size):
    """Long lines beside the letters that don't touch them: the border of a button, for example. They have to stay."""
    near = cv2.dilate(letters.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
    dark = ((cv2.absdiff(crop, behind).max(axis=2) > 24) & ~near).astype(np.uint8)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(dark, connectivity=8)
    long = np.flatnonzero((stats[:, 2] >= 2 * size) | (stats[:, 3] >= 2 * size))
    lines = np.zeros(crop.shape[:2], bool)
    if len(long) > 1 or len(long) and long[0]:
        for i in long:
            piece = labels == i
            if i and np.count_nonzero(piece & inside) < 0.1 * stats[i, 4] and \
                    min(stats[i, 2], stats[i, 3]) < size:
                lines |= piece
    return lines


def _on_a_button(crop, cover, inside, letters, size, color):
    """A button that is shaded from top to bottom has one color per row. Then both colors are known exactly, also if the letters
    nearly fill it. Returns (letter color, mask of the letters, what is behind them), or None if it isn't one."""
    border = _border(crop, letters, inside, size)
    rows, columns = np.flatnonzero(cover.any(axis=1)), np.flatnonzero(cover.any(axis=0))
    top, bottom, left, right = rows[0], rows[-1] + 1, columns[0], columns[-1] + 1
    part, out = crop[top:bottom, left:right].astype(np.float32), border[top:bottom, left:right]
    blocked, middle = np.flatnonzero(out.mean(axis=1) > 0.5), (bottom - top) // 2
    first, last = max([i + 1 for i in blocked if i < middle], default=0), min([i for i in blocked if i > middle], default=bottom - top)
    if last - first < 6 or right - left < 6 or not inside[top + first:top + last].any():
        return None
    top, bottom, part, out = top + first, top + last, part[first:last], out[first:last]  # behind the border is something else
    if color is not None:  # what never reaches the edge of the area is no button, so it is the letters: their dark outline isn't
        own = np.abs(part - np.asarray(color, np.float32)).max(axis=2) < 45
        rim = np.concatenate([own[:2].ravel(), own[-2:].ravel(), own[:, :2].ravel(), own[:, -2:].ravel()])
        sure = own.mean() > 0.08 and rim.mean() < 0.02
    best = None
    for guess in (color, BLACK, WHITE):
        if guess is None:
            continue
        away = np.abs(part - np.asarray(guess, np.float32)).max(axis=2)  # letters and their soft edges are closer to this than the button is
        low, high = np.percentile(away, (55, 85), axis=1, keepdims=True)
        shade = np.ma.median(np.ma.masked_array(part, np.repeat(((away < low) | (away > high))[..., None], 3, axis=2)), axis=1).filled(0)[:, None]
        far = np.abs(part - shade).max(axis=2)
        far[out] = 0
        real = np.median(part[far >= max(np.percentile(far, 95), 1)], axis=0)  # thin letters only have it in a few pixels
        if color is not None and sure and np.abs(real - np.asarray(color, np.float32)).max() > 100:
            continue
        line = real - shade
        # Rows that are as dark as the letters are the border of the button. Only what lies between them counts
        same = np.abs(line).max(axis=2).ravel() < 60
        within = (np.abs(part - real).max(axis=2) < 60).mean(axis=1) < 0.9  # a border goes all the way across, a stroke doesn't
        # A long stroke can fill most of a row. There, the button has about the color that it has above and below
        strong = np.abs(line).max(axis=2).astype(np.float32)
        usual = cv2.morphologyEx(strong, cv2.MORPH_CLOSE, np.ones((2 * round(0.2 * size) + 1, 1), np.uint8), borderType=cv2.BORDER_REPLICATE)
        dim = (usual - strong).ravel() > 6
        if (dim & within).any():
            clear = np.flatnonzero(~dim & ~same)
            if len(clear) < 0.5 * len(same):
                continue
            for row in np.flatnonzero(dim & within):
                shade[row] = [np.interp(row, clear, shade[clear, 0, c]) for c in range(3)]
            line = real - shade
        same = np.flatnonzero(same & ~within)
        above, below = max([i + 1 for i in same if i < len(part) // 2], default=0), min([i for i in same if i >= len(part) // 2], default=len(part))
        if below - above < 0.8 * size:
            continue
        used = np.s_[above:below]
        whole, out_of = part, out
        part, out, shade, line = part[used], out[used], shade[used], line[used]
        mixed = np.clip(((part - shade) * line).sum(axis=2) / np.maximum((line * line).sum(axis=2), 1), 0, 1)
        left_over = np.abs(part - (shade + mixed[..., None] * line)).max(axis=2)[~out]
        # Soft edges are of every kind. Many pixels with about the same mix are a second color behind the text
        if not left_over.size or np.percentile(left_over, 95) > 48 or np.median(left_over) > 8 or \
                ((mixed > 0.07) & (mixed < 0.3))[~out].mean() > 0.15 or (mixed < 0.07)[~out].mean() < 0.3 or \
                (mixed > 0.7)[~out].mean() < 0.03 or \
                np.percentile(np.abs(part - shade).max(axis=2)[~out & (mixed < 0.07)], 85) > 30 or \
                _changes_across(part, shade, ~out & (mixed < 0.3)):
            part, out = whole, out_of
            continue
        if _has_a_solid_part((mixed > 0.25) & ~out, size):
            part, out = whole, out_of
            continue
        score = float(left_over.mean())
        if best is None or score < best[0]:
            best = score, real, (mixed > 0.25) & ~out, cv2.blur(shade, (1, 3)).reshape(shade.shape) + _across(part, shade, ~out & (mixed < 0.07)), above, below, len(whole)
        part, out = whole, out_of
    if best is None:
        return None
    _, real, mine, shade, above, below, height = best
    if above:
        border[:top + above] = True
    if below < height:
        border[top + below:] = True
    behind = _behind(crop, letters | border, size)
    behind[top + above:top + below, left:right] = shade.clip(0, 255).round().astype(np.uint8)
    mask = np.zeros(letters.shape, bool)
    mask[top + above:top + below, left:right] = mine
    return tuple(int(v) for v in real), mask & inside, behind, border


def _has_a_solid_part(mask, size) -> bool:
    """Whether something in it is far too thick for a stroke of a letter: a part of a picture that lies behind the text."""
    k = max(5, round(0.36 * size))
    return bool(cv2.morphologyEx(mask.astype(np.uint8), cv2.MORPH_OPEN, np.ones((k, k), np.uint8), borderValue=0).any())


def _has_another_color(part, background, color, size) -> bool:
    """Whether a part of the area is neither the background nor a letter, nor the soft edge between them: a corner of something else
    that reaches in. An even cover would cut it off."""
    line = np.asarray(color, np.float32) - np.asarray(background, np.float32)
    away = part.astype(np.float32) - np.asarray(background, np.float32)
    share = np.clip((away @ line) / max(float(line @ line), 1.0), 0, 1)
    rest = np.abs(away - share[..., None] * line).max(axis=2) > 40
    k = max(3, round(0.14 * size))
    return bool(cv2.morphologyEx(rest.astype(np.uint8), cv2.MORPH_OPEN, np.ones((k, k), np.uint8), borderValue=0).any())


def _within_the_button(room, image, box, size):
    """All the space in a button, but not its border: a translation of two lines must not reach over that."""
    x0, y0, x1, y1 = box
    top, bottom = room[1], room[3]
    rows = np.median(image[top:bottom, x0:x1].astype(np.int16), axis=1)
    jumps = np.flatnonzero(np.abs(np.diff(rows, axis=0)).max(axis=1) > 34) + top  # between this row and the next one
    above, below = jumps[jumps < y0 + 2], jumps[jumps >= y1 - 3]
    top, bottom = int(above[-1]) + 1 if len(above) else top, int(below[0]) + 1 if len(below) else bottom
    far, pad = round(4 * size), max(3, round(0.15 * size))

    def free(columns):
        """How far it is to the border, counted from the text."""
        shades = np.median(columns.astype(np.int16), axis=0)
        ends = np.flatnonzero(np.abs(np.diff(shades, axis=0)).max(axis=1) > 34) if len(shades) > 1 else ()
        return max(0, int(ends[0]) + 1 - pad) if len(ends) else 0
    left, right = free(image[y0:y1, max(0, x0 - far):x0][:, ::-1]), free(image[y0:y1, x1:x1 + far])
    return min(room[0], x0 - left), top, max(room[2], x1 + right), bottom


def _changes_across(part, shade, seen):
    """Whether the background has another color in some columns than in the others, like a pattern behind the text. A button may
    be darker at both ends."""
    away = np.ma.median(np.ma.masked_array(np.abs(part - shade).max(axis=2), ~seen), axis=0).filled(0)
    edge = max(2, round(0.12 * len(away)))
    usual, most = np.percentile(away[edge:-edge], (50, 90)) if len(away) > 3 * edge else (0, 0)
    left, right = sorted((np.median(away[:edge // 2 + 1]), np.median(away[-(edge // 2 + 1):])))
    return most > 15 and usual < 0.2 * most or right > 15 and left < 0.3 * right


def _across(part, shade, seen):
    """How much lighter or darker each column is than the middle of the button."""
    enough = np.flatnonzero(seen.sum(axis=0) >= max(3, 0.15 * len(part)))
    if len(enough) < 0.3 * part.shape[1]:
        return np.zeros((1, part.shape[1], 3), np.float32)
    column = np.ma.median(np.ma.masked_array(part - shade, np.repeat(~seen[..., None], 3, axis=2)), axis=0).filled(0)
    column = np.stack([np.interp(np.arange(part.shape[1]), enough, column[enough, c]) for c in range(3)], axis=1)
    wide = max(3, part.shape[1] // 20 | 1)
    return cv2.blur(cv2.medianBlur(column[None].astype(np.float32), 5), (wide, 1), borderType=cv2.BORDER_REPLICATE)


BLACK, WHITE = (0, 0, 0), (255, 255, 255)


def _border(crop, letters, inside, size):
    """Long lines beside the letters that don't touch them: the border of a button, for example. They have to stay."""
    lines = _frame_lines(crop, _behind(crop, letters, size), letters, inside, size)
    return cv2.dilate(lines.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool) & ~letters if lines.any() else lines


def _keep_the_picture(crop, behind, letters, cover, size, colors=()):
    """A cover only has to be a guess where the letters are, made from the pixels right beside them. Between and beside the letters it
    shows the picture as it is, or every label over a picture would lie in a blurred spot. Something small that differs from the guess may be a stroke that wasn't recognized, so
    it is treated like one. What goes on outside, such as the edge of a shape, is a part of the picture."""
    if not letters.any():
        return behind
    grow = max(1, round(size * 0.08))
    strokes = cv2.dilate(letters.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * grow + 1, 2 * grow + 1)))
    reach = cv2.dilate(cover.astype(np.uint8), _square(max(2, round(size * 0.18))))
    rows, columns = np.flatnonzero(reach.any(axis=1)), np.flatnonzero(reach.any(axis=0))
    part = slice(max(0, rows[0] - 3), rows[-1] + 4), slice(max(0, columns[0] - 3), columns[-1] + 4)

    def small_ones(mask):
        """Without what goes on outside of the cover, or is larger than a letter."""
        count, labels, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
        height, width = mask.shape
        within = np.bincount(labels[reach > 0], minlength=count)
        small = (stats[:, 0] > 0) & (stats[:, 1] > 0) & (stats[:, 0] + stats[:, 2] < width) & (stats[:, 1] + stats[:, 3] < height) & \
            (within >= 0.3 * stats[:, 4]) & (np.maximum(stats[:, 2], stats[:, 3]) <= 2 * size)
        small[0] = False
        return small[labels].astype(np.uint8)
    for color in colors:  # strokes in the color of the letters that the mask doesn't have, such as of a character that the OCR missed
        if color is not None:
            strokes |= cv2.dilate(small_ones((_difference(crop, color) <= 60) & (_difference(behind, color) > 60)), _square(grow + 1))
    # What has the color that the picture has right above or below isn't a stroke, such as the part of a dark shape between two strokes
    picture = np.zeros(letters.shape, bool)
    top, bottom, aside = max(0, rows[0] - 2), min(len(crop) - 1, rows[-1] + 2), round(size / 2)
    for row in (top, bottom):
        for shift in (-aside, 0, aside):
            line = crop[row, np.clip(np.arange(crop.shape[1]) + shift, 0, crop.shape[1] - 1)]
            picture |= cv2.absdiff(crop, np.broadcast_to(line, crop.shape).copy()).max(axis=2) <= UNKNOWN_STROKE
    for color in colors:
        if color is not None:
            picture &= _difference(crop, color) > 60
    picture = cv2.morphologyEx(picture.astype(np.uint8), cv2.MORPH_OPEN, np.ones((4, 4), np.uint8)) > 0  # the soft edge of a stroke is thinner
    for again in (True, False):  # the first guess shows which strokes were missed
        guess = crop.copy()
        # The dark edge of a button right above the letters says nothing about what is behind them: it would run down into the gaps
        edges = np.zeros(strokes[part].shape, np.uint8)
        if colors and colors[0] is not None:
            edges = (_difference(crop[part], colors[0]) < 0.6 * _difference(behind[part], colors[0])).astype(np.uint8)
            edges |= _long_lines(crop[part], size)
            edges = cv2.dilate(edges, _square(1)) & (strokes[part] == 0)
        filled = cv2.inpaint(np.ascontiguousarray(crop[part]), strokes[part] | edges, 2, cv2.INPAINT_TELEA)
        guess[part] = np.where(edges[..., None] > 0, crop[part], filled)
        if again:
            other = ((cv2.absdiff(crop, behind).max(axis=2) > UNKNOWN_STROKE) & (strokes == 0) & ~picture).astype(np.uint8)
            unknown = small_ones(other)
            if not unknown.any():
                break
            strokes |= cv2.dilate(unknown, _square(1))
    return guess


def _long_lines(part, size):
    """Where a dark line goes straight across, much longer than a stroke, like the edge of a text field. Of any color, also if it is soft."""
    gray = cv2.cvtColor(np.ascontiguousarray(part), cv2.COLOR_RGB2GRAY)
    thin = cv2.morphologyEx(gray, cv2.MORPH_BLACKHAT, np.ones((max(5, round(0.45 * size)), 1), np.uint8))
    return cv2.morphologyEx((thin > 12).astype(np.uint8), cv2.MORPH_OPEN, np.ones((1, max(5, round(1.6 * size))), np.uint8))


def _soft_cover(crop, letters, cover, size, inside=None, button=None, colors=()):
    if button:
        behind, border = button[2].copy(), button[3]
        # What is about the same isn't a letter. As it is, it doesn't show where the cover ends
        same = (cv2.absdiff(crop, behind).max(axis=2) <= UNKNOWN_STROKE) & ~border & \
            (cv2.dilate((letters | button[1]).astype(np.uint8), _square(max(2, round(size * 0.1)))) == 0)
        behind[same] = crop[same]
    else:
        border = _border(crop, letters, inside, size) if inside is not None else np.zeros(letters.shape, bool)
        behind = _behind(crop, letters | border, size)
        behind = _keep_the_picture(crop, behind, letters, cover, size, colors)
    soft = max(2, round(size * 0.18))
    wide = cv2.dilate(cover.astype(np.uint8), np.ones((2 * soft + 1, 2 * soft + 1), np.uint8)).astype(np.float32)
    edge = cv2.GaussianBlur(wide, (0, 0), soft / 2)
    alpha = np.where(cover, 1.0, edge)
    alpha[border] = 0
    return np.dstack([behind, alpha * 255]).astype(np.uint8)


def _missed_letters(crop, lines, color, outline, size):
    """The OCR sometimes misses a character over a moving picture, at an end of a line or in the middle. It would stick out from
    under the cover. Returns a mask of such letters and the rects that have to be covered too. `lines` lie in the crop."""
    letters, rects = np.zeros(crop.shape[:2], bool), []
    k = max(3, round(size * 0.3))
    for n, (a, b, c, d) in enumerate(lines):
        others = [r for i, r in enumerate(lines) if i != n and min(r[3], d) - max(r[1], b) > 0.5 * min(r[3] - r[1], d - b)]
        for start, end, step in ((c, min([r[0] for r in others if r[0] >= c - 2] + [c + 3 * size, crop.shape[1]]), 1),
                                 (max([r[2] for r in others if r[2] <= a + 2] + [a - 3 * size, 0]), a, -1)):
            start, end, top, bottom = int(start), int(end), max(0, b - k // 2), min(crop.shape[0], d + k // 2)
            if end - start < 3:
                continue
            part = crop[top:bottom, start:end]
            near = (_difference(part, color) <= 45).astype(np.uint8)
            thin = near & ~cv2.morphologyEx(near, cv2.MORPH_OPEN, np.ones((k, k), np.uint8))  # not a bright sky or wall
            dark = cv2.dilate((_difference(part, outline) <= 60).astype(np.uint8), np.ones((5, 5), np.uint8))
            columns = np.flatnonzero((thin & dark).sum(axis=0) >= 2)  # strokes right beside the color of the outline
            if step < 0:
                columns = (end - start - 1) - columns[::-1]
            reach = 0  # goes on while there is no larger gap than between two characters
            for x in columns:
                if x - reach > 0.6 * size:
                    break
                reach = int(x) + 1
            if reach < 0.08 * size:
                continue
            x0, x1 = (start, start + reach) if step > 0 else (end - reach, end)
            if reach > 0.3 * size and thin[max(0, b - top):d - top, x0 - start:x1 - start].mean() < 0.08:
                continue  # an icon that only has a few dots in the color of the letters
            rects.append((x0, top, x1, bottom))
            strokes = np.zeros(crop.shape[:2], np.uint8)
            strokes[top:bottom, x0:x1] = thin[:, x0 - start:x1 - start]
            letters |= cv2.dilate(strokes, np.ones((2 * (k // 3) + 1,) * 2, np.uint8)).astype(bool)
    return letters, rects


def follow_background(image, look, letters, at) -> Optional[Look]:
    """A new cover for the same text while a film or a game moves behind it. Much quicker than read_look, so it can keep
    up. `letters` is a mask of the letters, `at` is where it lies. None: the letters stick out of the cover, so the
    whole look has to be read again. Returns `look` itself if the background is still about the same.
    Without `letters`, other text is there now, and only what is around the cover counts."""
    height, width = look.patch.shape[:2]
    x, y = look.patch_at
    crop, mask = image[y:y + height, x:x + width], np.zeros((height, width), bool)
    if letters is None:
        if crop.shape[:2] != mask.shape:
            return look
        return _with_behind(look, _behind(crop, look.patch[..., 3] > 250, look.size))
    dx, dy = at[0] - x, at[1] - y
    part = letters[max(0, -dy):max(0, height - dy), max(0, -dx):max(0, width - dx)]
    if crop.shape[:2] != mask.shape or not part.size:
        return None
    mask[max(0, dy):max(0, dy) + part.shape[0], max(0, dx):max(0, dx) + part.shape[1]] = part
    alpha = look.patch[..., 3]
    beside = (alpha > 250) & (cv2.dilate(mask.astype(np.uint8), _square(max(2, round(look.size * 0.15)))) == 0)
    if beside.any() and float(cv2.absdiff(crop, look.patch[..., :3].copy()).max(axis=2)[beside].mean()) <= SAME_MOVING:
        return look  # what can be seen between the letters is still the same
    if np.count_nonzero(mask) < 0.95 * np.count_nonzero(letters) or np.count_nonzero(mask & (alpha < 200)) > 0.05 * np.count_nonzero(mask):
        return None
    return _with_behind(look, _keep_the_picture(crop, _behind(crop, mask, look.size), mask, alpha > 250, look.size, (look.measured or None,)))


def _with_behind(look, behind):
    alpha = look.patch[..., 3]
    if float(cv2.absdiff(behind, look.patch[..., :3].copy()).mean()) <= SAME_MOVING:
        return look
    patch = np.dstack([behind, alpha])
    return replace(look, patch=np.ascontiguousarray(patch), background=tuple(int(v) for v in patch[alpha > 250][:, :3].mean(axis=0)),
                   own_color=look.own_color or look.color)


def _whole_letters(crop, lines, background, size):
    """OCR boxes often cut off a comma or the end of a stroke. Make the lines include those pieces, so
    nothing sticks out from under the cover. Anything larger, such as a frame, is left alone."""
    different = (_difference(crop, background) > 20).astype(np.uint8)
    _, _, stats, _ = cv2.connectedComponentsWithStats(different, connectivity=8)
    near, far = round(size * 0.35), round(size * 0.65)
    x0, y0 = stats[1:, 0], stats[1:, 1]
    x1, y1 = x0 + stats[1:, 2], y0 + stats[1:, 3]
    result = []
    for a, b, c, d in lines:
        ours = (x0 < c + near) & (x1 > a - near) & (y0 < d + near) & (y1 > b - near) & \
               (x0 >= a - far) & (x1 <= c + far) & (y0 >= b - far) & (y1 <= d + far) & \
               (x0 > 0) & (y0 > 0) & (x1 < crop.shape[1]) & (y1 < crop.shape[0])
        result.append((min(a, *x0[ours]), min(b, *y0[ours]), max(c, *x1[ours]), max(d, *y1[ours]))
                      if ours.any() else (a, b, c, d))
    return [tuple(int(v) for v in r) for r in result]


def _with_cut_off_letters(crop, lines, color, size):
    """The box may end within the first or last letter, or right before it. Where a shape in the picture touches that letter, only
    its color tells what belongs to it."""
    near = (_difference(crop, color) <= 45).astype(np.uint8)
    _, _, stats, _ = cv2.connectedComponentsWithStats(near, connectivity=8)
    x0, y0 = stats[1:, 0], stats[1:, 1]
    x1, y1 = x0 + stats[1:, 2], y0 + stats[1:, 3]
    slack, result = max(2, round(0.12 * size)), []
    for a, b, c, d in lines:
        fits = (y0 >= b - slack) & (y1 <= d + slack) & (x1 - x0 <= 1.2 * size) & (y1 - y0 >= 0.3 * size) & \
            (x0 > 0) & (x1 < crop.shape[1]) & (stats[1:, 4] < 0.6 * (x1 - x0) * (y1 - y0))
        right = fits & (x0 < c + 0.3 * size) & (x1 > c + 1) & (x1 <= c + 1.2 * size)
        left = fits & (x1 > a - 0.3 * size) & (x0 < a - 1) & (x0 >= a - 1.2 * size)
        result.append((int(min(a, *x0[left])) if left.any() else a, b, int(max(c, *x1[right])) if right.any() else c, d))
    return result


def _trimmed(image, rect, background, size, sides=True):
    """Keep a cover off the edge of whatever is right next to the text, such as a window on top of it. In a low bar, a long stroke
    of the first letter looks like such an edge, but there both `sides` are known to be free."""
    height, width = image.shape[:2]
    x0, y0, x1, y1 = max(0, rect[0]), max(0, rect[1]), min(width, rect[2]), min(height, rect[3])
    if x1 - x0 < 4 or y1 - y0 < 4:
        return x0, y0, x1, y1
    other = _difference(image[y0:y1, x0:x1], background) > 20
    columns, rows = other.mean(axis=0) > 0.9, other.mean(axis=1) > 0.9
    most = round(size * 0.7)

    def edge(full):
        """How far from this side something else reaches in."""
        found = np.flatnonzero(full[:min(most, len(full) // 3)])
        return int(found[-1]) + 1 if len(found) else 0
    if not sides:
        columns[:] = False
    return x0 + edge(columns), y0 + edge(rows), x1 - edge(columns[::-1]), y1 - edge(rows[::-1])


def _room_in_picture(image, box, size):
    """The same over a picture. Nothing is really empty there, but icons, other letters and the edges of a button have hard
    edges, and a translation must not touch those."""
    height, width = image.shape[:2]
    x0, y0, x1, y1 = box
    far, near, halo = round(6 * size), round(1.1 * size), max(3, round(0.3 * size))
    a, b, c, d = max(0, x0 - far), max(0, y0 - near - halo), min(width, x1 + far), min(height, y1 + near + halo)
    part = cv2.blur(image[b:d, a:c], (3, 3))

    def hard(p, q):  # where one of the three colors jumps
        reds, greens, blues = cv2.split(cv2.absdiff(p, q))
        return cv2.max(cv2.max(reds, greens), blues) > 34

    def edges(top, bottom, start, end):  # only of the part that is needed: this has to be quick
        end, bottom = min(end, part.shape[1]), min(bottom, part.shape[0])
        found = np.zeros((max(0, bottom - top), max(0, end - start)), bool)
        i, j = max(1, start), min(part.shape[1] - 1, end)
        if i < j and len(found):
            found[:, i - start:j - start] |= hard(part[top:bottom, i + 1:j + 1], part[top:bottom, i - 1:j - 1])
        i, j = max(1, top), min(part.shape[0] - 1, bottom)
        if i < j and found.size:
            found[i - top:j - top] |= hard(part[i + 1:j + 1, start:end], part[i - 1:j - 1, start:end])
        return found

    def free(rows, axis, share):
        """How far it is to the next hard edge."""
        blocked = np.flatnonzero(rows.mean(axis=axis) > share)
        return int(blocked[0]) if len(blocked) else rows.shape[1 - axis]
    beside = edges(max(0, y0 - b), y1 - b, 0, part.shape[1])
    # The edge of a see-through button is faint, but it is straight
    rows = part[max(0, y0 - b):y1 - b]
    colors = cv2.reduce(rows, 0, cv2.REDUCE_AVG, dtype=cv2.CV_32F)[0] if len(rows) else np.zeros((part.shape[1], 3))
    step = np.abs(colors[2:] - colors[:-2]).max(axis=1)
    beside = beside | np.pad(step > 9, 1)[None]
    right = free(beside[:, x1 - a + halo:], 0, 0.1) if x1 + halo < c else 0
    left = free(beside[:, :max(0, x0 - a - halo)][:, ::-1], 0, 0.1) if x0 - halo > a else 0
    x0, x1 = x0 - (left + halo - 4 if left > 4 else 0), x1 + (right + halo - 4 if right > 4 else 0)
    x0, x1 = max(0, x0), min(width, x1)
    middle = edges(0, part.shape[0], max(0, box[0] - a), box[2] - a)
    down = free(middle[y1 - b + halo:], 1, 0.03) if y1 + halo < d else 0
    up = free(middle[:max(0, y0 - b - halo)][::-1], 1, 0.03) if y0 - halo > b else 0
    return x0, max(0, y0 - (up + halo - 3 if up > 3 else 0)), x1, min(height, y1 + (down + halo - 3 if down > 3 else 0))


def _room(image, box, background, plain, size, pad):
    """Empty space around the text that the translation may also use. It's usually longer than the original."""
    height, width = image.shape[:2]
    x0, y0, x1, y1 = box
    if not plain:
        return _room_in_picture(image, box, size)
    room = _room_on_one_color(image, box, background, size, pad)
    if room[2] < x1 + 8 * size:  # a button whose color changes from top to bottom, for example, or a pattern. That is no edge
        inside = _room_in_picture(image, box, size)
        return min(room[0], inside[0]), min(room[1], inside[1]), max(room[2], inside[2]), max(room[3], inside[3])
    return room


def _room_on_one_color(image, box, background, size, pad):
    height, width = image.shape[:2]
    x0, y0, x1, y1 = box

    def free(pixels, axis):
        """How many rows or columns are empty, counted from the text."""
        if pixels.size == 0:
            return 0
        colors = np.median(pixels[::2] if axis == 0 else pixels[:, ::2], axis=axis)
        shown = (colors[None] if axis == 0 else colors[:, None]).astype(np.int16)
        even = (_largest(np.abs(pixels.astype(np.int16) - shown)) <= PLAIN_TOLERANCE + 5).mean(axis=axis) >= 0.985
        # The color may change slowly, as in a gradient, but not suddenly: that is the edge of something
        steps = np.abs(np.diff(colors, axis=0, prepend=[background])).max(axis=1) <= PLAIN_TOLERANCE
        same = even & steps & (np.abs(colors - background).max(axis=1) <= 40)
        return len(same) if same.all() else int(same.argmin())

    gap, far, near = round(size * 0.25), round(20 * size), round(4 * size)
    right = free(image[y0:y1, x1 + pad:x1 + far], 0)
    left = free(image[y0:y1, max(0, x0 - far):max(0, x0 - pad)][:, ::-1], 0)
    x0, x1 = min(x0, x0 - pad - left + gap), max(x1, x1 + pad + right - gap)
    x0, x1 = max(0, x0), min(width, x1)
    down = free(image[y1 + pad:y1 + near, x0:x1], 1)
    up = free(image[max(0, y0 - near):max(0, y0 - pad), x0:x1][::-1], 1)
    return x0, max(0, min(y0, y0 - pad - up + gap)), x1, min(height, max(y1, y1 + pad + down - gap))


def step_aside():
    """The worker replaces this: other threads wait here for a moment while it looks at the screen."""


def _shows_as_a_box(image, cover, color) -> bool:
    """Whether the edge of an even cover could be seen, because the button around it gets a little lighter or darker."""
    a, b, c, d = (int(v) for v in cover)
    if c - a < 4 or d - b < 4:
        return False
    sides = [image[max(0, b - 2):b, a:c], image[d:d + 2, a:c], image[b:d, max(0, a - 2):a], image[b:d, c:c + 2]]
    steps = [_difference(side, color).ravel() for side in sides if side.size]
    if not steps:
        return False
    steps = np.concatenate(steps)
    return float(((steps >= EDGE_SEEN) & (steps <= 40)).mean()) >= 0.12  # a larger one is where the bar itself ends


def _button_without_letters(crop, line, pad, color, letters):
    """What a button or bar looks like without its text, if its color only changes slowly, as in a gradient. In the form of
    _on_a_button, or None: then it is a picture. A smooth surface is laid through the pixels between the letters."""
    height, width = letters.shape
    a, b, c, d = max(0, line[0] - pad), max(0, line[1] - pad), min(width, line[2] + pad), min(height, line[3] + pad)
    if c - a < 8 or d - b < 8:
        return None
    part = crop[b:d, a:c].astype(np.float32)
    free = (cv2.dilate(letters[b:d, a:c].astype(np.uint8), _square(1)) == 0) 
    unlike = _difference(crop[b:d, a:c], color)
    free &= (unlike > 90) | (unlike > 40) & (cv2.dilate(letters[b:d, a:c].astype(np.uint8), _square(3)) == 0)  # or it is a soft edge
    away_from_letters = cv2.dilate(letters[b:d, a:c].astype(np.uint8), _square(3)) == 0
    if free.mean() < 0.12 or (~free & away_from_letters)[max(0, line[1] - b):max(0, line[3] - b)].mean() > 0.04:
        return None  # something else is as dark as the letters
    y, x = np.mgrid[-1:1:complex(0, d - b), -1:1:complex(0, c - a)].astype(np.float32)
    shape = np.stack([x ** i * y ** j for i in range(3) for j in range(5)], axis=-1)  # small buttons change quickly from top to bottom
    use, guess = free.copy(), None
    use[:max(0, line[1] - b)] = use[max(0, line[3] - b):] = False  # above and below may be the edge
    for _ in range(3):  # each time without what doesn't belong to it, such as the dark edge of the button
        rows, columns = np.nonzero(use)
        if len(rows) < 60:
            return None
        some = slice(None, None, max(1, len(rows) // 3000))
        known = shape[rows[some], columns[some]]
        found = np.linalg.solve(known.T @ known + 1e-3 * np.eye(shape.shape[-1], dtype=np.float32), known.T @ part[rows[some], columns[some]])
        guess = np.clip(shape @ found, 0, 255).astype(np.float32)
        away = np.abs(part - guess).max(axis=2)
        use = free & (away <= max(12.0, float(np.median(away[free])) * 3))
    even = np.array([f.any() and float(np.median(r[f])) <= 12 for f, r in zip(free, away)])
    own = slice(max(0, line[1] - b) + 1, max(0, line[3] - b) - 1)  # the rows of the text itself
    inner = free.copy()
    inner[~even] = False
    inner &= cv2.dilate((~free).astype(np.uint8), _square(1)) == 0  # without the soft edges of the letters
    if not even[own].size or even[own].mean() < 0.85 or not inner.any() or float(np.percentile(away[inner], 92)) > 14:
        return None
    # On a button, the few pixels that differ are spread out. If they are all in one place, the edge of a shape in a picture is there
    beside, wide = np.s_[own, max(0, line[0] - a):line[2] - a], max(5, (line[3] - line[1]) // 3)
    between = inner | away_from_letters
    between[~even] = False
    seen, other = ((mask[beside].sum(axis=0).astype(np.float32)) for mask in (between, between & (away > 20)))
    seen, other = (np.convolve(v, np.ones(wide, np.float32), "same") for v in (seen, other))
    if (other > np.maximum(0.25 * seen, 4)).any():
        return None
    first, last = np.flatnonzero(even)[[0, -1]]
    if first > own.start or last < own.stop - 1:
        return None  # the letters would stick out
    marks = _difference(crop[b:d, a:c], color) <= 60
    for rows in (marks[max(0, first - 2):first], marks[last + 1:last + 3]):
        if any(0.01 < row.mean() < 0.6 for row in rows):
            return None  # they do. The edge of a button goes all the way across
    behind, mine = crop.copy(), letters.copy()
    covered = cv2.dilate((~free).astype(np.uint8), _square(1))  # the button itself stays as it is around the letters
    share = np.where(covered > 0, 1.0, cv2.GaussianBlur(covered.astype(np.float32), (0, 0), 1.0))[..., None]
    share[:first] = share[last + 1:] = 0
    behind[b:d, a:c] = np.clip(guess * share + part * (1 - share), 0, 255).astype(np.uint8)
    mine[:b + first] = mine[b + last + 1:] = False  # the dark edge of the button isn't a letter
    return color, mine, behind, np.zeros(letters.shape, bool)


def _not_the_button(crop, line, color, outline):
    """Dark letters fill a small button, so its own color between them can look like the letters. What goes on beside the text is
    the button. Returns the real color of the letters, or None if there is no mistake."""
    a, b, c, d = line
    third = (d - b) // 3
    sides = [crop[b + third:d - third, max(0, a - 6):max(0, a - 1)], crop[b + third:d - third, c + 1:c + 6]]
    if any(side.size < 9 for side in sides):
        return None
    if any(color_distance(_color(side.reshape(-1, 3)), color) > 45 for side in sides):
        return None
    if outline is not None:
        return outline if color_distance(color, outline) > 100 else None
    part = crop[b:d, a:c]
    others = part[_difference(part, color) > 100]
    return _color(others) if len(others) > 0.08 * part.shape[0] * part.shape[1] else None


def _full_stops(crop, lines, color, background, size):
    """The OCR often leaves out the full stop or the dots at the end of a line. Over a picture they would stay beside the cover.
    Returns a mask of them and their rects. `lines` lie in the crop."""
    found, rects = np.zeros(crop.shape[:2], np.uint8), []
    apart = color_distance(color, background)
    if apart < 45:
        return found.astype(bool), rects
    marks = (_difference(crop, color) <= max(60, 0.6 * apart)).astype(np.uint8)
    _, labels, stats, _ = cv2.connectedComponentsWithStats(marks, connectivity=8)
    for n, (a, b, c, d) in enumerate(lines):
        end = c
        for i in sorted(range(1, len(stats)), key=lambda i: stats[i, 0]):
            x, y, w, h, area = stats[i]
            if end - 2 <= x <= end + 0.9 * size and max(w, h) <= 0.4 * size and area >= 3 and x + w < crop.shape[1] and \
                    y > b + 0.3 * (d - b) and y + h <= d + 0.25 * size and x + w - c < 2 * size and \
                    not any(q <= x + w and p >= x and r < y + h and s > y for j, (p, r, q, s) in enumerate(lines) if j != n):
                found |= (labels == i).astype(np.uint8)
                rects.append((int(x), int(y), int(x + w), int(y + h)))
                end = x + w
    return cv2.dilate(found, _square(1)).astype(bool), rects


def read_look(image, lines, size, vertical=False, old: Optional[Look] = None) -> Optional[Look]:
    """`image` is an RGB array. Returns None if the text isn't inside it."""
    height, width = image.shape[:2]
    found = lines
    lines = [(max(0, a), max(0, b), min(width, c), min(height, d)) for a, b, c, d in lines]
    lines = [r for r in lines if r[2] - r[0] >= 2 and r[3] - r[1] >= 2]
    if not lines:
        return None
    size = max(float(size), 6.0)
    pad = cover_pad(size)
    box = union(lines)
    margin = max(4, round(size * 0.7)) + pad
    beside = margin if vertical else max(margin, round(size * 1.7))  # a character may be missing there, see _missed_letters
    left, top = max(0, box[0] - beside), max(0, box[1] - margin)
    crop = image[top:box[3] + margin, left:box[2] + beside]
    inside, cover, near = (np.zeros(crop.shape[:2], bool) for _ in range(3))
    reach = pad + max(2, round(size * 0.25))
    for a, b, c, d in lines:
        for mask, grow in ((inside, 1), (cover, pad), (near, reach)):
            mask[max(0, b - grow - top):d + grow - top, max(0, a - grow - left):c + grow - left] = True
    around = near & ~cover
    if not around.any():  # the text fills the whole area
        around = ~inside if (~inside).any() else inside
    ring = crop[around]
    background = _color(ring)
    plain = float((_difference(ring, background) <= PLAIN_TOLERANCE).mean()) >= (
        PLAIN_SHARE if old is None else PLAIN_SHARE + (0.12 if old.patch is not None else -0.12))  # don't flip-flop

    between, bar = _color(crop[inside]), False
    # The bar may be most of what is around the text, or the picture above and below it is
    in_a_bar = color_distance(between, background) > PLAIN_TOLERANCE or not vertical and len(lines) == 1 and \
        _ends_close_by(image, lines[0], between, size)
    if in_a_bar and float((_difference(crop[inside], between) <= PLAIN_TOLERANCE).mean()) >= 0.35 and \
            _is_on_a_bar(crop, [(a - left, b - top, c - left, d - top) for a, b, c, d in lines], between, size):
        background, plain, bar = between, True, True
        a, b, c, d = lines[0]
        inset = round(0.25 * (d - b))
        over, under = _rows_of_the_bar(image, (a, b + inset, c, d - inset), background, size, shaded=True)
        if (b < over or d > under) and under - over > 0.6 * (d - b):
            # The box of the OCR reaches over the edge of the bar, and that edge is no part of the letters
            b, d, tall = max(b, over), min(d, under), d - b
            look = read_look(image, [(a, b, c, d)], size * (d - b) / tall, vertical, old)
            if look is not None:
                look.found = found
            return look
        # Above and below is the dark edge of the bar, which has the color of the letters. Only what is beside them counts
        beside_it = np.zeros(around.shape, bool)
        beside_it[b - top:d - top, max(0, a - left - reach):c - left + reach] = True
        around = beside_it & ~inside
    elif plain and _has_two_tones(crop[inside], ring, background):
        plain = False  # an even color would show as a box there, or leave the letters on the other color uncovered
    elif not plain:
        # Right at the edge of a window, half of the surroundings belong to something else. What counts then is
        # that the space between the letters has one color, which some of the surroundings have too.
        share = [float((_difference(pixels, between) <= PLAIN_TOLERANCE).mean()) for pixels in (crop[inside], ring)]
        if share[0] >= 0.5 and share[1] >= 0.3:
            background, plain = between, not _has_two_tones(crop[inside], ring, between)
    if plain:
        lines = [(a + left, b + top, c + left, d + top) for a, b, c, d in _whole_letters(
            crop, [(a - left, b - top, c - left, d - top) for a, b, c, d in lines], background, size)]
        box = union(lines)
    step_aside()
    color, outline, letters = _letter_colors(crop, inside, around, np.asarray(background, float), plain)
    if color is not None and not vertical and len(lines) == 1:
        local = tuple(int(v) - (left, top)[i % 2] for i, v in enumerate(lines[0]))
        real = _not_the_button(crop, local, color, outline)
        if real is not None:
            letters = (_difference(crop, real) <= 0.55 * color_distance(real, color)) & inside
            color, outline, plain = real, None, False
    button = None if plain or vertical or len(lines) > 1 or box[2] - box[0] > 14 * size else _on_a_button(crop, cover, inside, letters, size, color)
    if button:
        color, letters, outline = button[0], button[1], None
    has_edge = outline is not None and contrast(color, outline) > 4  # letters that can be read in front of anything
    if color is not None and not plain and contrast(color, background) < 2 and not has_edge and button is None:
        # That was a dark edge around bright letters
        inner = crop[letters & (_difference(crop, np.asarray(background, float)) > 110)]
        if len(inner) > 0.15 * letters.sum() and contrast(_color(inner), background) > 3:
            color, outline = _color(inner), None
    step_aside()
    if color is not None and not vertical and color_distance(color, background) > 45:
        local = [(a - left, b - top, c - left, d - top) for a, b, c, d in lines]
        whole = _with_cut_off_letters(crop, local, color, size)
        if whole != local:
            lines = [(a + left, b + top, c + left, d + top) for a, b, c, d in whole]
            box = union(lines)
            strokes = _difference(crop, color) <= 60
            for (a, b, c, d), (e, f, g, h) in zip(whole, local):
                cover[max(0, b - pad):d + pad, max(0, a - pad):c + pad] = inside[b:d, a:c] = True
                strokes[f:h, e:g] = strokes[:, :max(0, a)] = strokes[:, c:] = False
                strokes[:max(0, b)] = strokes[d:] = False
                letters |= strokes if len(lines) == 1 else False
    stops = []
    if color is not None and not plain and not vertical and button is None:
        missed, stops = _full_stops(crop, [(a - left, b - top, c - left, d - top) for a, b, c, d in lines], color, background, size)
        letters |= missed
        for a, b, c, d in stops:
            cover[max(0, b - pad):d + pad, max(0, a - pad):c + pad] = True
    if color is None:
        color = black_or_white(background)
    elif not plain and outline is not None and not vertical:
        missed, places = _missed_letters(crop, [(a - left, b - top, c - left, d - top) for a, b, c, d in lines], color, outline, size)
        letters |= missed
        for a, b, c, d in places:
            cover[max(0, b - pad):d + pad, max(0, a - pad):c + pad] = True
    ink, slant, bold = (), 0.0, False
    known = old is not None and old.ink and not vertical  # the same letters: only their cover is new, see with_background
    if known:
        ink, slant, bold = old.ink, old.slant, old.bold
    elif not vertical:
        boxes, slant, bold = _ink(crop, [(a - left, b - top, c - left, d - top) for a, b, c, d in lines], letters, color, outline, background, size)
        ink = tuple(v + (left, top)[i % 2] for i, v in enumerate(union(boxes)))
    step_aside()
    room = old.room if known else _room(image, box, background, plain, size, pad)
    if button and not known:
        room = _within_the_button(room, image, box, size)
    if ink and not plain and len(lines) == 1:  # narrow letters such as in ヒーロー look smaller than they are
        tall = ink[3] - ink[1]
        size = max(min(size, tall / 0.88), min(1.35 * size, tall / 0.95))
    look = Look(lines, size, color, background, vertical=vertical, outline=outline, found=found, ink=ink, slant=slant, bold=bold,
                room=room, letters=letters, letters_at=(left, top), measured=tuple(color))
    if plain:
        look.covers = [_trimmed(image, (a - pad, b - pad, c + pad, d + pad), background, size, not bar) for a, b, c, d in lines]
        if bar:  # its dark edge isn't a letter
            a, b, c, d = look.covers[0]
            over, under = _rows_of_the_bar(image, (a, b, c, d), background, size)
            if _is_sharp(image, a, c, over, under, background):  # not the soft shadow of a window
                b, d = over, under
                look.covers = [(a, b, c, d)]
                letters[:max(0, b - top)] = letters[max(0, d - top):] = False
            elif old is not None and len(old.covers) == 1 and max(abs(x - y) for x, y in zip(old.covers[0], look.covers[0])) <= pad:
                look.covers = list(old.covers)  # while a shadow falls on it, it keeps its size
        open_ = letters.copy()
        for a, b, c, d in look.covers:
            open_[max(0, b - top):max(0, d - top), max(0, a - left):max(0, c - left)] = False
        # The even color ends within the text, so some letters would stay. Then what is behind each of them has to be guessed
        plain = np.count_nonzero(open_) <= 0.01 * np.count_nonzero(letters) and not any(_has_another_color(
            image[b:d, a:c], background, color, size) for a, b, c, d in look.covers if c > a and d > b) and \
            all(cover[0] <= line[0] + 2 and cover[2] >= line[2] - 2 for cover, line in zip(look.covers, lines)) and \
            (vertical or old is not None or not any(_shows_as_a_box(image, r, background) for r in look.covers))
        look.covers = look.covers if plain else []
    if not plain:
        step_aside()
        if not vertical and len(lines) == 1:
            a, b, c, d = lines[0]
            button = _button_without_letters(crop, (a - left, b - top, max([c - left] + [r[2] for r in stops]), d - top), pad, color, letters) or button
            if button and not known:
                p, q, r, s = _within_the_button(look.room, image, box, size)  # not as far as an icon beside the text
                look.room = max(p, min(look.room[0], box[0] - round(size))), q, min(r, max(look.room[2], box[2] + round(size))), s
        soft = _soft_cover(crop, letters, cover, size, None if vertical else inside, button, (color, outline))
        look.patch, look.patch_at = np.ascontiguousarray(soft), (left, top)
        look.background = tuple(int(v) for v in soft[cover][:, :3].mean(axis=0))
    return readable(look)


def _is_on_a_bar(crop, lines, color, size) -> bool:
    """Whether the text stands in a bar that is hardly taller than it, such as the hints of a game. Above and below is the picture
    then, but on both sides of the text its color goes on."""
    if len(lines) > 1:
        return False
    a, b, c, d = lines[0]
    wide, inset = max(4, round(1.1 * size)), round(0.15 * (d - b))
    sides = [crop[b + inset:d - inset, max(0, a - 3 - wide):max(0, a - 3)], crop[b + inset:d - inset, c + 3:c + 3 + wide]]
    # The picture shines through a little, so the bar isn't exactly the same everywhere
    share = [float((_difference(side, color) <= 2 * PLAIN_TOLERANCE).mean()) if side.size else 0.0 for side in sides]
    return min(share) >= 0.55 and max(share) >= 0.8  # the OCR may have missed a small character at one end


def _rows_of_the_bar(image, cover, color, size, shaded=False):
    """The cover goes exactly to the edges of the bar: a row that is left out shows, and so does one too many.
    With `shaded`, the bar may get lighter or darker toward its edge, and only a sudden step ends it."""
    a, b, c, d = cover
    wide = max(4, round(1.1 * size))
    columns = np.r_[max(0, a - wide):a, c:min(image.shape[1], c + wide)]

    def goes_on(row, before):
        if not 0 <= row < len(image):
            return False
        return float((_difference(image[row, columns][None], color) <= 2 * PLAIN_TOLERANCE).mean()) > 0.6 or \
            shaded and float(np.median(cv2.absdiff(image[row, columns], image[before, columns]).max(axis=1))) <= PLAIN_TOLERANCE
    if not len(columns):
        return b, d
    far = round(0.5 * size)
    while far and goes_on(b - 1, b):
        b, far = b - 1, far - 1
    far = round(0.5 * size)
    while far and goes_on(d, d - 1):
        d, far = d + 1, far - 1
    return b, d


def _ends_close_by(image, line, color, size) -> bool:
    a, b, c, d = line
    inset = round(0.25 * (d - b))
    top, bottom = _rows_of_the_bar(image, (a, b + inset, c, d - inset), color, size)
    return top > b - 0.25 * size and bottom < d + 0.25 * size and _is_sharp(image, a, c, top, bottom, color)


def _is_sharp(image, a, c, top, bottom, color) -> bool:
    """The edge of a bar is sharp. The shadow of a window that lies near the text isn't."""
    rows = [r for r in (image[max(0, top - 2):top, a:c], image[bottom:bottom + 2, a:c]) if r.size]
    return bool(rows) and min(float(np.median(_difference(r, color))) for r in rows) > 30


def _has_two_tones(inside, ring, background) -> bool:
    """Whether the edge between two even colors runs through the text, as on a checkered picture."""
    other = ring[_difference(ring, background) > PLAIN_TOLERANCE]
    if len(other) < 0.05 * len(ring):
        return False
    tone = np.median(other, axis=0)
    return color_distance(tone, background) > PLAIN_TOLERANCE and all(
        float((_difference(pixels, tone) <= PLAIN_TOLERANCE).mean()) > share for pixels, share in ((inside, 0.06), (ring, 0.05)))


def readable(look):
    """Make sure the text can be read. An outline only helps on a busy background, and is always the same kind."""
    if look.patch is None and look.glow:
        return look  # see _like_the_row
    if look.patch is None:
        look.outline = None
        if contrast(look.color, look.background) < MIN_CONTRAST:
            look.color = black_or_white(look.background)
    else:
        if look.outline is None and contrast(look.color, look.background) < MIN_CONTRAST / 1.5:
            look.color = black_or_white(look.background)
        look.glow = look.glow or look.outline is None
        look.outline = black_or_white(look.color) if look.outline is not None or not _is_clear(look) else None
    return look


def _is_clear(look) -> bool:
    """Whether the text can be read well everywhere on what is behind it, so that it needs no outline that the original doesn't have."""
    x, y = look.patch_at
    x0, y0, x1, y1 = look.box
    behind = look.patch[max(0, y0 - y):max(1, y1 - y):2, max(0, x0 - x):max(1, x1 - x):3, :3].reshape(-1, 3)
    if not len(behind):
        return False
    bright = behind.astype(int).sum(axis=1)
    ends = behind[np.argsort(bright)[[len(bright) // 50, -1 - len(bright) // 50]]]
    return min(contrast(look.color, tuple(int(v) for v in end)) for end in ends) >= MIN_CONTRAST


def moved(look, dx, dy):
    """The same look somewhere else."""
    def there(r):
        return r[0] + dx, r[1] + dy, r[2] + dx, r[3] + dy
    return replace(look, lines=[there(r) for r in look.lines], found=[there(r) for r in look.found],
                   room=there(look.room), patch_at=(look.patch_at[0] + dx, look.patch_at[1] + dy),
                   covers=[there(r) for r in look.covers],
                   letters_at=(look.letters_at[0] + dx, look.letters_at[1] + dy), ink=look.ink and there(look.ink))


def color_distance(a, b):
    return max(abs(x - y) for x, y in zip(a, b))


def _belong_together(a, b):
    """Two texts that were surely meant to have the same style. In a menu or list, the measured size may differ
    more: it depends on which characters happen to be in the text."""
    if a.vertical != b.vertical or (a.patch is None) != (b.patch is None):
        return False
    if color_distance(a.color, b.color) > (ALIKE_COLOR if a.patch is None else ALIKE_OVER_PICTURES) and not (
            a.patch is not None and min(contrast(l.color, l.background) for l in (a, b)) < 3.5):  # that must be the glow, not the letters
        return False
    x, y, slack = a.box, b.box, max(a.size, b.size) * 0.4
    if a.patch is not None:
        if max(x[0] - y[2], y[0] - x[2]) > 10 * max(a.size, b.size):
            return False  # another part of the screen
        if abs(a.slant - b.slant) > 0.1 and min((l.box[2] - l.box[0]) / l.size for l in (a, b)) > 3.5:
            return False
    gap = max(x[1] - y[3], y[1] - x[3], 0)
    in_list = gap < 4 * max(a.size, b.size) and \
        min(abs(x[0] - y[0]), abs(x[2] - y[2]), abs(x[0] + x[2] - y[0] - y[2]) / 2) <= slack or \
        abs(x[1] + x[3] - y[1] - y[3]) / 2 <= slack
    # The size of a word of two or three characters is hardly more than a guess
    short = min(max(l.box[2] - l.box[0], l.box[3] - l.box[1]) / l.size for l in (a, b)) < 5
    return max(a.size, b.size) / min(a.size, b.size) <= ((1.28 if not short else 1.55 if a.patch is None else 1.35) if in_list else 1.15)


def match_styles(new, existing=()):
    """Give similar texts exactly the same size and color. Looks that are already on the screen never change:
    new ones follow them. Returns the new looks, in the same order."""
    result, groups = list(new), []
    for i in sorted(range(len(new)), key=lambda i: -len(new[i].lines) * new[i].size):
        # Rather one in the same column, then the one that is most like it: beside a chat there may be a larger title
        leader = min((e for e in existing if _belong_together(new[i], e)), default=None, key=lambda e: (
            abs(e.box[0] - new[i].box[0]) > 0.4 * new[i].size, max(e.size, new[i].size) / min(e.size, new[i].size)))
        if leader:
            result[i] = replace(with_style(new[i], leader.size, leader.color), slant=leader.slant, bold=leader.bold)
            continue
        group = next((g for g in groups if any(_belong_together(new[i], new[j]) for j in g)
                      and new[i].size / new[g[0]].size > 0.6), None)
        if group:
            group.append(i)
        else:
            groups.append([i])
    for group in groups:
        size = statistics.median(new[i].size for i in group)
        # Thin letters are partly mixed with the background, so the strongest color is the real one
        color = max((new[i] for i in group), key=lambda l: contrast(l.color, l.background)).color
        # One menu has one kind of letters. How much a single short label leans can't be told for sure
        slant = statistics.median(new[i].slant for i in group for _ in range(max(1, round((new[i].box[2] - new[i].box[0]) / new[i].size))))
        bold = sum(new[i].bold for i in group) * 2 >= len(group)
        for i in group:
            result[i] = replace(with_style(new[i], size, color), slant=slant, bold=bold)
    return _same_colors(new, _like_the_row(result, existing))


def _like_the_row(looks, existing=()):
    """The labels in one row of a menu have one color. If some of them lie on a darker part of the picture, the color of all of them
    is kept there too, with a soft light around the letters. One white label between black ones looks broken, and so does a single
    one that leans or is bold. `existing`: what is on the screen already, which the new ones follow."""
    result = list(looks)

    def beside(look, others):
        return [o for o in others if o is not look and not o.vertical and len(o.lines) == 1 and 0.75 < o.size / look.size < 1.33 and
                abs(o.box[1] + o.box[3] - look.box[1] - look.box[3]) / 2 <= 0.4 * look.size]

    def is_alike(look, o):
        return bool(o.measured) and color_distance(o.measured, look.measured) <= ALIKE_COLOR
    for i, look in enumerate(looks):
        if not look.measured or look.vertical or len(look.lines) > 1:
            continue
        row = beside(look, looks)
        alike = [o for o in row if is_alike(look, o)]
        shown = [o for o in beside(look, existing) if is_alike(look, o)]
        if len(shown) >= 2 or len(alike) >= 2:
            like = shown if len(shown) >= 2 else [look, *alike]
            # How thick the letters are can be told better from a long label
            wide = [o.box[2] - o.box[0] for o in like]
            bold = sum(w for w, o in zip(wide, like) if o.bold) > 0.5 * sum(wide)
            result[i] = look = replace(look, bold=bold)
        if len(alike) < 2 or len(alike) <= 0.5 * len(row):
            continue
        if len(alike) >= 3:
            result[i] = replace(look, slant=look.slant if any(o.slant for o in alike) else 0.0)
        if color_distance(look.color, look.measured) > ALIKE_COLOR:
            color = look.measured
            result[i] = replace(result[i], color=color, outline=black_or_white(color), glow=True, own_color=color)
    return result


def _same_colors(before, after):
    """Dark labels on a dark picture become white, or nobody could read them. Then the ones beside them that lie on a brighter
    part of it do too: a menu whose labels are partly black and partly white looks broken."""
    turned = [i for i, look in enumerate(after) if look.patch is not None or before[i].outline is None
              if color_distance(look.color, before[i].color) > 150 and contrast(look.color, before[i].color) > 10]
    for i in turned:
        for k, look in enumerate(after):
            if look.patch is not None and color_distance(look.color, before[i].color) <= ALIKE_COLOR and before[k].size / before[i].size < 1.3 and \
                    abs(look.box[1] + look.box[3] - after[i].box[1] - after[i].box[3]) / 2 <= 0.4 * look.size:
                after[k] = with_style(look, look.size, after[i].color)
    return after


def with_style(look, size, color):
    return readable(replace(look, size=size, color=color))


def _in_the_shape_of(new: Look, covers) -> Look:
    """The same cover, but only as large as these rects."""
    left, top = new.patch_at
    height, width = new.patch.shape[:2]
    if any(a < left or b < top or c > left + width or d > top + height for a, b, c, d in covers):
        return new
    patch = new.patch.copy()
    patch[..., 3] = 0
    for a, b, c, d in covers:
        patch[b - top:d - top, a - left:c - left, 3] = 255
    return replace(new, patch=patch)


def with_background(old: Look, new: Look, recolored=True) -> Look:
    """The look for text that is still there while the background changed. Only the cover follows. The color stays,
    unless the original letters changed color too and it couldn't be read any more. Returns `old` itself if the difference isn't worth redrawing for."""
    shape = old.shape or (tuple(old.covers) if old.patch is None else ())
    if shape and new.patch is not None and color_distance(old.background, new.background) < 60:
        new = _in_the_shape_of(new, shape)  # only a shadow fell on it, for example, so the cover doesn't get larger
    else:
        shape = ()
    if (old.patch is None) != (new.patch is None):
        same = False
    elif old.patch is None:
        same = color_distance(old.background, new.background) <= PLAIN_TOLERANCE and old.covers == new.covers
    else:
        same = old.patch.shape == new.patch.shape and old.patch_at == new.patch_at and \
            float(np.abs(old.patch[..., :3].astype(np.int16) - new.patch[..., :3]).mean()) <= SAME_BACKGROUND
    if same:
        return old
    look = replace(old, background=new.background, patch=new.patch, patch_at=new.patch_at, covers=new.covers, shape=shape,
                   own_color=old.own_color or old.color)
    if look.outline is None and look.patch is not None and not _is_clear(look) and contrast(look.color, look.background) >= 1.5:
        look.outline = black_or_white(look.color)  # it was easy to read without one until now
    if look.outline is None:
        look.color = look.own_color if not recolored or contrast(look.own_color, look.background) >= 3 else \
            old.color if contrast(old.color, look.background) >= 3 else black_or_white(look.background)
    return look


def in_this_light(pixels, look) -> Look:
    """The same cover in the shade that its button has now: another button may have been highlighted when it was seen last. Takes far
    less than a millisecond. Afterwards, the cover is read exactly. `pixels` is a screenshot in BGRA."""
    if look.patch is None:
        if not look.covers:
            return look
        a, b, c, d = look.covers[0]
        part, cover = pixels[b:d:2, a:c:3, 2::-1], np.asarray(look.background, np.float32)
        if not part.size:
            return look
        now = np.median(part.reshape(-1, 3), axis=0)
        if float((_difference(part, now) <= 6).mean()) < 0.6:
            return look  # not one even color: the soft shadow of a window that lies close by, for example
        shift = now - cover
    else:
        x, y = look.patch_at
        height, width = look.patch.shape[:2]
        part = pixels[y:y + height:3, x:x + width:3, 2::-1].astype(np.float32)
        cover = look.patch[::3, ::3]
        if part.shape[:2] != cover.shape[:2]:
            return look
        free = cover[..., 3] > 250
        if look.letters is not None and look.letters.any():  # the letters are still there, and say nothing about the button
            grow = max(1, round(look.size * 0.12))
            wide = cv2.dilate(look.letters.astype(np.uint8), _square(grow))
            dx, dy = x - look.letters_at[0], y - look.letters_at[1]
            rows, columns = np.arange(0, height, 3) + dy, np.arange(0, width, 3) + dx
            inside = (rows >= 0) & (rows < wide.shape[0]), (columns >= 0) & (columns < wide.shape[1])
            near = np.zeros(free.shape, bool)
            near[np.ix_(*inside)] = wide[np.ix_(rows[inside[0]], columns[inside[1]])] > 0
            free &= ~near
        if np.count_nonzero(free) < 12:
            return look
        shift = np.median((part - cover[..., :3])[free], axis=0)
        # Another light changes all of it by about the same. Otherwise something else is there now, and reading it exactly has to find out
        if float((np.abs(part - cover[..., :3] - shift).max(axis=2)[free] <= 30).mean()) < 0.7:
            return look
    if not PLAIN_TOLERANCE < np.abs(shift).max() < 90:
        return look

    def shifted(color):
        return np.clip(np.asarray(color, np.float32) + shift, 0, 255)
    background = tuple(int(v) for v in shifted(look.background))
    if contrast(look.color, background) < 3:
        return look
    if look.patch is None:
        return replace(look, background=background)
    patch = np.dstack([shifted(look.patch[..., :3]).astype(np.uint8), look.patch[..., 3]])
    return replace(look, background=background, patch=np.ascontiguousarray(patch))


def like_the_page(looks) -> list:
    """When a menu comes up, one of its labels may just lie under a highlight, and then its color can't be measured well.
    It gets the color that most others have, if that can be read there: the highlight moves on in a moment."""
    result = list(looks)
    if len(looks) >= 6:  # nor can the weight of a single label. A page seldom has two for letters of the same size and color
        for i, look in enumerate(looks):
            same = [o for o in looks if 0.7 < o.size / look.size < 1.4 and color_distance(o.color, look.color) <= ALIKE_COLOR]
            if len(same) >= 6:
                bold = sum(o.bold for o in same) >= 0.5 * len(same)
                slant = 0.0 if sum(o.slant > 0 for o in same) < 0.3 * len(same) else look.slant
                looks[i] = result[i] = replace(look, bold=bold, slant=slant)
    for i, look in enumerate(looks):
        same = [o for o in looks if 0.8 < o.size / look.size < 1.25 and o is not look]
        usual = [o.color for o in same if o.patch is not None]
        if look.patch is not None or len(usual) < 0.7 * len(same) or len(usual) < 6:
            continue
        color = tuple(int(np.median(c)) for c in zip(*usual))
        if color_distance(color, look.color) > 45 and contrast(color, look.background) >= 3 and \
                sum(color_distance(color, c) <= 60 for c in usual) >= 0.7 * len(usual):
            result[i] = replace(look, color=color, own_color=color)
    return result


def _edges(look):
    """Where the text really begins and ends. The OCR sometimes misses the first word of a line, and then its box begins too late."""
    if not look.ink or len(look.lines) > 1 or look.vertical:
        return look.box
    a, b = look.box, look.ink
    return min(a[0], b[0]), a[1], max(a[2], b[2]), a[3]


def set_alignment(looks, width):
    """Decide which side each text lines up on, from its own lines, its neighbours and the space around it."""
    for look in looks:
        if look.align:
            continue  # decided earlier, and it shouldn't jump around
        x0, y0, x1, y1 = _edges(look)
        slack = max(3.0, look.size * 0.3)
        if look.vertical:
            look.align = "center"
            continue
        if len(look.lines) > 1:
            spread = {"left": [r[0] for r in look.lines], "center": [(r[0] + r[2]) / 2 for r in look.lines],
                      "right": [r[2] for r in look.lines]}
            spread = {side: max(v) - min(v) for side, v in spread.items()}
            best = min(spread, key=spread.get)
            look.align = "left" if spread["left"] <= slack else best
            continue
        votes, about = {"left": 0, "center": 0, "right": 0}, 0  # about: those with nearly the same middle
        for other in looks:
            if other is look or other.vertical or not 0.7 < other.size / look.size < 1.4:
                continue
            o = _edges(other)
            if max(o[1] - y1, y0 - o[3]) > 5 * look.size:
                continue  # too far up or down to belong together
            votes["left"] += abs(o[0] - x0) <= slack
            votes["right"] += abs(o[2] - x1) <= slack
            votes["center"] += abs((o[0] + o[2]) - (x0 + x1)) / 2 <= slack / 2
            about += abs((o[0] + o[2]) - (x0 + x1)) / 2 <= slack
        # The same space on both sides, such as in a button or a subtitle, means centered
        before, after = x0 - look.room[0], look.room[2] - x1
        in_button = 0 < look.room[0] and look.room[2] < width and abs(before - after) <= 2 * slack and \
            (before < 12 * look.size if look.patch is None else 0.4 * look.size < before < 5.5 * look.size)
        best = max(votes, key=votes.get)
        if best == "left" and in_button and (votes["center"] == votes["left"] or about >= votes["left"] and x1 - x0 < 4 * look.size):
            best = "center"  # labels of about the same length in buttons below each other
        if in_button and abs(before - after) <= slack and votes[best] <= 1 + votes["center"]:
            best = "center"  # one other label that happens to end at the same place says less than the button around it
        if look.patch is not None and 0 < look.room[0] and look.room[2] < width and max(before, after) <= 0.9 * look.size and \
                votes[best] <= 1 + votes["center"]:
            best = "center"  # a button that is just as wide as its text
        if best == "left" and votes["center"] >= votes["left"] and look.room[0] > 0 and before > 1.5 * look.size and \
                (any(votes.values()) or x1 - x0 < 6 * look.size):  # a longer one that stands alone is a line of a dialogue
            best = "center"  # the same beside icons. A text that lines up on the left has its edge there
        if votes["left"] and x1 - x0 > 12 * look.size:
            best = "left"  # the rows of a list. Long ones fill it, so their other ends are about the same too, which says nothing
        if best == "right" and x1 - x0 > 12 * look.size:
            # Long rows of a list end at about the same place too. When those rows begin at one place, this one does as well, and
            # the OCR only missed its first word
            starts = [e[0] for e in map(_edges, (o for o in looks if o is not look and not o.vertical and len(o.lines) == 1))
                      if abs(e[2] - x1) <= slack and max(e[1] - y1, y0 - e[3]) <= 5 * look.size]
            usual = statistics.median(starts) if starts else x0
            if sum(abs(s - usual) <= slack for s in starts) >= 2 and look.room[0] - slack <= usual < x0 < usual + 0.5 * (x1 - usual):
                look.lines = [(int(usual), y0, x1, y1)]
                look.align = "left"
                continue
            best = "left"  # and a long line never looks wrong where the original one begins
        if votes[best] and best != "right" or votes["right"] > 1 or x1 - x0 > 12 * look.size and best == "left" and votes["right"]:
            look.align = best
            continue
        if votes["right"] and not votes["left"] and not votes["center"] and 0 < after < 2.5 * look.size and before > 2 * after and \
                x1 - x0 < 6 * look.size:
            look.align = "right"  # a short label that ends where another one does, right before its box or arrow
            continue
        in_button |= best == "center"
        in_area = abs((x0 + x1) - width) <= width * 0.03
        # Labels in a row, such as below the pictures of a game's main menu: each one belongs to what is above its middle
        row = sum(o is not look and not o.vertical and abs(o.box[1] + o.box[3] - y0 - y1) <= slack and 0.8 < o.size / look.size < 1.25 and
                  max(o.box[0] - x1, x0 - o.box[2]) > 1.5 * look.size for o in looks)
        in_row = row >= 2 and look.patch is not None or row >= 3
        in_row &= not before <= 0.4 * look.size < after - 0.8 * look.size  # but not when each one stands right beside its icon
        look.align = "center" if in_button or in_area or in_row else "left"
