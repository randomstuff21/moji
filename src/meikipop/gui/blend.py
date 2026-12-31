# meikipop/gui/blend.py
"""Draws translations so they look like part of the original picture (the "Blend In" style).

translate/look.py has already found the colors, size, alignment and empty space. This file picks the
font size and line breaks, covers the original text and writes the translation on top.
"""
import re
from dataclasses import dataclass

from PyQt6.QtCore import Qt, QPointF, QRectF
from PyQt6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainterPath, QTextOption, QTransform

from meikipop.config.config import config
from meikipop.translate.look import LARGE, color_distance

SMALLEST = 11        # never smaller than this, in pixels
GLOW = 45            # of 255. It is drawn eight times, a little apart
SHRINK_TO = 0.6      # and never below this part of the original's size
GROUP_SHRINK_TO = 0.75  # one long text can't make a whole menu smaller than this
ALIGN = {"left": Qt.AlignmentFlag.AlignLeft, "center": Qt.AlignmentFlag.AlignHCenter,
         "right": Qt.AlignmentFlag.AlignRight}


@dataclass
class Placed:
    text: str
    look: object
    font_px: int
    rect: QRectF        # where the translation goes
    fits: bool          # False: it is longer than the empty space, so it needs its own background
    block: object = None
    room: QRectF = None  # where it may go
    base: QFont = None
    scale: float = 1.0
    line_height: float = 0.0  # only for a single line


def overlay_font() -> QFont:
    """The one font for everything that translate mode shows."""
    font = QFont(config.font_family) if config.font_family else QFont()
    font.setStyleHint(QFont.StyleHint.SansSerif)
    font.setWeight(QFont.Weight.Normal)
    return font


def _styled(base: QFont, look) -> QFont:
    font = QFont(base)
    if look.bold:
        font.setWeight(QFont.Weight.DemiBold)
    return font


def _size_for(text, font: QFont, height) -> float:
    """The font size at which these letters are as tall as that, from the top of the tallest to the bottom of the lowest one."""
    font.setPixelSize(100)
    letters = QPainterPath()
    letters.addText(QPointF(0, 0), font, text)
    return 100 * height / max(letters.boundingRect().height(), 50)


def _size_of(original, look, font: QFont) -> float:
    """The font size that these letters must have to be as wide as they are. Over a moving picture their height is sometimes measured
    wrongly, because something behind them has the same color, but that hardly changes the width of a whole word."""
    font.setPixelSize(100)
    letters = QPainterPath()
    letters.addText(QPointF(0, 0), font, original)
    x0, y0, x1, y1 = look.ink
    return 100 * (x1 - x0 - look.slant * (y1 - y0)) / max(letters.boundingRect().width(), 50)


def _onto_letters(item):
    """Move a single line so that its letters start (or are centered, or end) exactly where the original's do, on the same middle
    line. Fonts leave a little space around letters, and slanted ones stick out of their box."""
    ink = getattr(item.look, "ink", ())
    if not ink or not item.fits or item.line_height == 0:
        return item
    font = _styled(item.base, item.look)
    font.setPixelSize(item.font_px)
    metrics = QFontMetricsF(font)
    letters = QPainterPath()
    wide = metrics.horizontalAdvance(item.text)
    # See paint_text: that is where it puts the first letter
    start = {"left": -1, "right": 1}.get(item.look.align, 0)
    letters.addText(QPointF(start, metrics.ascent()), font, item.text)
    box = _leaning(item.look.slant, item.rect.height() / 2).map(letters).boundingRect()
    x0, y0, x1, y1 = (v * item.scale for v in ink)
    x = {"left": x0 - box.left(), "right": x1 - box.right()}.get(item.look.align, (x0 + x1) / 2 - box.center().x())
    y = (y0 + y1) / 2 - (metrics.ascent() - metrics.capHeight() / 2)
    part = {"left": 0, "right": 1}.get(item.look.align, 0.5)
    if item.look.patch is None and not item.look.slant and abs(y - item.rect.top()) <= 2.5 and \
            abs(x + wide * part - item.rect.left() - item.rect.width() * part) <= item.scale:
        return item  # on a plain background it is good as it is
    limit = max(3.0, 0.45 * item.font_px)  # it only ever has to go a little. Anything else is a mistake
    if abs(y - item.rect.top()) <= limit and item.room.left() - limit <= x + box.left() and x + box.right() <= item.room.right() + 1:
        item.rect = QRectF(x, y, wide, item.rect.height())
    return item


def _leaning(slant, middle) -> QTransform:
    return QTransform(1, 0, -slant, 1, slant * middle, 0)


def _rect(edges, scale):
    return QRectF(edges[0] * scale, edges[1] * scale, (edges[2] - edges[0]) * scale, (edges[3] - edges[1]) * scale)


def _keep_clear(room: QRectF, box: QRectF, others):
    """Shrink the room so the translation can't run into other text. If the other one is diagonally beside it, only the smaller
    part of the room is given up: a centered label would move to the side otherwise."""
    for other in others:
        if not room.intersects(other) or box.intersects(other):
            continue
        ways = []  # (how much of the room is lost, what to do)
        if other.left() >= box.right():
            ways.append(((room.right() - other.left() + 4) / room.width(), room.setRight, min(room.right(), other.left() - 4)))
        elif other.right() <= box.left():
            ways.append(((other.right() + 4 - room.left()) / room.width(), room.setLeft, max(room.left(), other.right() + 4)))
        if other.top() >= box.bottom():
            ways.append(((room.bottom() - other.top() + 2) / room.height(), room.setBottom, min(room.bottom(), other.top() - 2)))
        elif other.bottom() <= box.top():
            ways.append(((other.bottom() + 2 - room.top()) / room.height(), room.setTop, max(room.top(), other.bottom() + 2)))
        if ways:
            _, change, to = min(ways, key=lambda way: way[0])
            change(to)
    return room


def _place(box: QRectF, room: QRectF, align: str, w: float, h: float, many_lines: bool):
    """Put a w x h text where the original was, moved only as far as needed to stay inside the room."""
    x = {"left": box.left(), "right": box.right() - w}.get(align, box.center().x() - w / 2)
    y = box.top() if many_lines and h > box.height() and align == "left" else box.center().y() - h / 2
    x = max(room.left(), min(x, room.right() - w))
    y = max(room.top(), min(y, room.bottom() - h))
    return QRectF(x, y, w, h)


def fit(text: str, look, scale: float, base: QFont, others=(), largest=0, original="") -> Placed:
    """Largest font, up to the original's size, that fits. A single line stays a single line if it can.
    `largest` is the size that similar texts already have."""
    box = _rect(look.box, scale)
    room = _keep_clear(_rect(look.room, scale).united(box), box, others)
    if look.align == "center" and look.patch is not None and look.outline and look.size >= LARGE and len(look.lines) == 1 and not look.vertical:
        # A large word in front of the picture, such as "Ready!". What is beside it is the picture, not the edge of a button
        wider = box.adjusted(-2.5 * look.size * scale, 0, 2.5 * look.size * scale, 0)
        room = room.united(_keep_clear(wider, box, others))
    # Keep the side that the original lines up on, so lists and columns stay straight
    if look.align == "left":
        room.setLeft(box.left())
    elif look.align == "right":
        room.setRight(box.right())
    size = look.size
    if look.patch is not None and look.ink and len(look.lines) == 1 and not look.vertical:
        size = min(size, _size_for(text, _styled(base, look), look.ink[3] - look.ink[1]))  # never bigger than what it replaces
        if re.search(r"[\u3400-\u9fff\uac00-\ud7af]", original):  # these always fill about this part of their font size
            size = min(size, (look.ink[3] - look.ink[1]) / 0.92, max(_size_of(original.strip(), look, _styled(base, look)), 0.6 * size))
    full = max(SMALLEST, round(size * scale))
    if largest and look.patch is not None:
        # How tall a few letters are doesn't tell their size exactly, but the labels around them have the same one
        wanted = min(largest, round(look.size * scale))
        if wanted > full and len(look.lines) == 1:
            font = _styled(base, look)
            font.setPixelSize(wanted)
            if QFontMetricsF(font).horizontalAdvance(text) + 2 + look.slant * wanted <= room.width():
                full = wanted  # but not if it would need a second line then
        largest = min(largest, full)
    smallest = min(full, max(SMALLEST, round(full * SHRINK_TO)))
    sizes = sorted({max(smallest, round(full * (1 - i * 0.05))) for i in range(9)}, reverse=True)
    if largest:
        sizes = [largest] + [px for px in sizes if px < largest]
    font = _styled(base, look)
    single = len(look.lines) == 1 and not look.vertical
    flags = int(Qt.TextFlag.TextWordWrap)
    # Over a picture, two lines that replace a title go around its middle: below it they look like they belong to what comes next
    title = single and look.patch is not None and bool(look.ink)
    middle = _rect(look.ink, scale).center().y() if title else 0
    for_two = 2 * min(middle - room.top(), room.bottom() - middle) if title else room.height()
    if single:
        if title and for_two < 2.6 * sizes[-1]:  # in a small button, a few pixels less are better than a second line that hangs out of it
            sizes += [px for px in range(sizes[-1] - 1, max(6, round(0.6 * look.size * scale)) - 1, -1)]
        for px in sizes:
            if px < min(full, largest or full) * (0.65 if look.patch is None else 0.8) and for_two > px * 2.6:
                break  # two larger lines read better than one tiny line
            font.setPixelSize(px)
            metrics = QFontMetricsF(font)
            w = metrics.horizontalAdvance(text) + 2 + look.slant * px
            if w <= room.width() and "\n" not in text:
                return _onto_letters(Placed(text, look, px, _place(box, room, look.align, w, metrics.height(), False), True,
                                            None, room, base, scale, metrics.height()))
    between = (box.width() + room.width()) / 2

    def in_place(w, h):
        rect = _place(_rect(look.ink, scale) if title else box, room, look.align, w, h, not title)
        if title and look.align == "left":
            rect.translate(1 - QFontMetricsF(font).leftBearing(text[0]), 0)  # fonts leave a little space before a letter
        return rect
    widths = [room.width()] if single else [between, room.width()] if look.vertical else \
        [box.width(), between, room.width()]
    # First try to stay about as tall as the original, then use all the space there is
    for height, tries in ((box.height() * 1.15, [px for px in sizes if px >= full * 0.8]), (room.height() + 2, sizes)):
        for px in tries:
            font.setPixelSize(px)
            metrics = QFontMetricsF(font)
            for width in widths:
                need = metrics.boundingRect(QRectF(0, 0, width, 10000), flags, text)
                if need.height() <= height and need.width() <= width + 1:
                    return Placed(text, look, px, in_place(min(need.width() + 2, room.width()), need.height()), True)
    font.setPixelSize(sizes[-1])
    need = QFontMetricsF(font).boundingRect(QRectF(0, 0, room.width(), 10000), flags, text)
    return Placed(text, look, sizes[-1], in_place(max(need.width() + 2, 1), need.height()), False)


def _alike(a, b):
    """Whether two texts should have the same size: the same style, and in one list, menu or row."""
    if abs(a.size - b.size) > 0.06 * a.size or color_distance(a.color, b.color) > 30 or a.vertical != b.vertical:
        return False
    x, y, slack = a.box, b.box, a.size * 0.6
    wide = [box[2] - box[0] for box in (x, y)]
    if max(wide) > 12 * a.size and max(wide) > 3 * min(wide):
        return False  # a button beside a sentence, which often needs smaller letters
    beside = abs(x[1] + x[3] - y[1] - y[3]) / 2 <= slack
    gap = max(x[1] - y[3], y[1] - x[3], 0)
    in_line = min(abs(x[0] - y[0]), abs(x[2] - y[2]), abs(x[0] + x[2] - y[0] - y[2]) / 2) <= slack
    return beside or in_line and gap < 6 * a.size


def _groups(blocks):
    groups = []
    for b in blocks:
        joined = [g for g in groups if any(_alike(b.look, o.look) for o in g)]
        groups = [g for g in groups if all(g is not j for j in joined)] + [[b] + [o for g in joined for o in g]]
    return groups


def arrange(blocks, scale: float, base: QFont, bounds: QRectF, before=()):
    """Place every translation, so that none covers another one or text that isn't translated yet.
    `before` is the last result: what was placed then stays exactly as it is, and so does a text
    whose `spot` is known."""
    kept = {id(p.block): p for p in before}
    placed = {id(b): kept[id(b)] for b in blocks if id(b) in kept}
    for b in blocks:
        spot = getattr(b, "spot", None)
        if spot and spot.rect and spot.text == b.translated:
            placed[id(b)] = Placed(b.translated, b.look, spot.px, QRectF(*(v * scale for v in spot.rect)), spot.fits, b)
    if len(placed) == len(blocks):
        return [placed[id(b)] for b in blocks]
    originals = [(b, _rect(b.look.box, scale)) for b in blocks]

    def put(block, largest=0):
        others = [o for b, o in originals if b is not block] + \
                 [p.rect for key, p in placed.items() if key != id(block)]
        item = fit(block.translated, block.look, scale, base, others, largest, getattr(block, "original", ""))
        item.block = block
        if not item.fits:  # keep it on the screen at least
            item.rect.moveTop(max(bounds.top(), min(item.rect.top(), bounds.bottom() - item.rect.height())))
        placed[id(block)] = item

    new = []
    for group in _groups(blocks):
        # On the screen already, or just now: these don't change any more
        fixed = [placed[id(b)].font_px for b in group if id(b) in placed] or [b.font_px for b in group if b.font_px]
        waiting = [b for b in group if id(b) not in placed]
        new += waiting
        size = min(fixed) if fixed else 0
        for block in waiting:
            put(block, block.font_px or size)
        if not fixed and len(waiting) > 1:
            # One size for all of them. A text with very little space may be smaller, but doesn't shrink the rest.
            if len(waiting) > 2:  # the size that most of them were measured at, not that of the word with the lowest letters
                found = sorted(placed[id(b)].font_px for b in waiting)
                usual = min(px for px in found if px >= 0.88 * found[(len(found) - 1) // 2])
                for block in waiting:
                    put(block, usual)
            full = max(SMALLEST, round(waiting[0].look.size * scale))
            size = max(min(placed[id(b)].font_px for b in waiting), min(full, round(full * GROUP_SHRINK_TO)))
            for block in waiting:
                if placed[id(block)].font_px != size:
                    put(block, size)
    _line_up([placed[id(b)] for b in new], [p for p in placed.values() if all(p.block is not b for b in new)])
    return [placed[id(b)] for b in blocks]


def _line_up(placed, fixed=()):
    """OCR boxes are a pixel or two off. Put texts that clearly share a row or a left edge exactly in line.
    `fixed` ones stay where they are, and the others follow them."""
    for row in (True, False):
        def usable(p):
            return p.fits and (len(p.look.lines) == 1 if row else p.look.align == "left")

        def middle(p):
            if row:
                return p.rect.center().y()
            if not p.line_height or not p.text:
                return p.rect.left()
            font = _styled(p.base, p.look)  # fonts leave a different space before each letter, see _onto_letters
            font.setPixelSize(p.font_px)
            return p.rect.left() + QFontMetricsF(font).leftBearing(p.text[0])
        left_over = [p for p in placed if usable(p)]
        while left_over:
            first = left_over.pop(0)
            limit = max(2.0, first.font_px * 0.2) if first.look.patch is None else 1.0

            def near(p):
                return abs(middle(p) - middle(first)) <= limit and \
                    abs(p.font_px - first.font_px) <= max(1, first.font_px * 0.1)
            group = [first] + [p for p in left_over if near(p)]
            left_over = [p for p in left_over if all(p is not g for g in group)]
            leaders = [middle(p) for p in fixed if usable(p) and near(p)] or \
                ([middle(p) for p in group] if len(group) > 1 else [])
            if leaders:
                target = sorted(leaders)[len(leaders) // 2]
                for p in group:
                    p.rect.translate(*((0, target - middle(p)) if row else (target - middle(p), 0)))


def covered_area(item: Placed, scale: float):
    """Everything the translation and its cover touch, in screenshot pixels."""
    pad = item.look.pad
    x0, y0, x1, y1 = item.look.box
    r = item.rect.adjusted(-3, -1, 3, 1)
    return (int(min(x0 - pad, r.left() / scale)), int(min(y0 - pad, r.top() / scale)),
            int(max(x1 + pad, r.right() / scale)) + 1, int(max(y1 + pad, r.bottom() / scale)) + 1)


def paint_cover(painter, item: Placed, scale: float):
    """Hide the original text."""
    look = item.look
    painter.setPen(Qt.PenStyle.NoPen)
    if look.patch is not None:
        h, w = look.patch.shape[:2]
        image = QImage(look.patch.data, w, h, w * 4, QImage.Format.Format_RGBA8888)
        painter.drawImage(_rect((*look.patch_at, look.patch_at[0] + w, look.patch_at[1] + h), scale), image)
    else:
        painter.setBrush(QColor(*look.background))
        for rect in look.covers:
            painter.drawRect(_rect(rect, scale))
        if getattr(item.block, "caption", False):  # the next words of a live caption may come up behind it
            painter.drawRect(item.rect.adjusted(-3, -1, 3, 1))
    if not item.fits:
        color = QColor(*look.background)
        color.setAlpha(255 if look.patch is None else 215)
        painter.setBrush(color)
        painter.drawRoundedRect(item.rect.adjusted(-3, -1, 3, 1), 4, 4)


def paint_text(painter, item: Placed, base: QFont):
    font = _styled(base, item.look)
    font.setPixelSize(item.font_px)
    painter.setFont(font)
    option = QTextOption(ALIGN[item.look.align])
    option.setWrapMode(QTextOption.WrapMode.WordWrap)
    rect = item.rect.adjusted(-1, 0, 1, 2)
    if item.look.slant:
        painter.save()
        painter.setTransform(_leaning(item.look.slant, rect.height() / 2) *
                             QTransform.fromTranslate(rect.left(), rect.top()), True)
        rect.moveTo(0, 0)
    if item.look.outline is not None:
        around = QColor(*item.look.outline)
        if item.look.glow:
            around.setAlpha(GLOW)
        painter.setPen(around)
        o = max(1.0, item.font_px / 18)
        for dx, dy in ((-o, 0), (o, 0), (0, -o), (0, o), (-o * .7, -o * .7), (o * .7, -o * .7),
                       (-o * .7, o * .7), (o * .7, o * .7)):
            painter.drawText(rect.translated(QPointF(dx, dy)), item.text, option)
    painter.setPen(QColor(*item.look.color))
    painter.drawText(rect, item.text, option)
    if item.look.slant:
        painter.restore()
