# meikipop/gui/blend.py
"""Draws translations so they look like part of the original picture (the "Blend In" style).

translate/look.py has already found the colors, size, alignment and empty space. This file picks the
font size and line breaks, covers the original text and writes the translation on top.
"""
import time
from dataclasses import dataclass

from PyQt6.QtCore import Qt, QPointF, QRectF
from PyQt6.QtGui import QColor, QFont, QFontMetricsF, QImage, QTextOption

from meikipop.config.config import config

SMALLEST = 11        # never smaller than this, in pixels
SHRINK_TO = 0.6      # and never below this part of the original's size
SETTLE_SIZE = 2.5    # seconds in which the size of a menu may still change, while its translations are coming in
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


def overlay_font() -> QFont:
    """The one font for everything that translate mode shows."""
    font = QFont(config.font_family) if config.font_family else QFont()
    font.setStyleHint(QFont.StyleHint.SansSerif)
    font.setWeight(QFont.Weight.Normal)
    return font


def _rect(edges, scale):
    return QRectF(edges[0] * scale, edges[1] * scale, (edges[2] - edges[0]) * scale, (edges[3] - edges[1]) * scale)


def _keep_clear(room: QRectF, box: QRectF, others):
    """Shrink the room so the translation can't run into other text."""
    for other in others:
        if not room.intersects(other) or box.intersects(other):
            continue
        if other.left() >= box.right():
            room.setRight(min(room.right(), other.left() - 4))
        elif other.right() <= box.left():
            room.setLeft(max(room.left(), other.right() + 4))
        elif other.top() >= box.bottom():
            room.setBottom(min(room.bottom(), other.top() - 2))
        elif other.bottom() <= box.top():
            room.setTop(max(room.top(), other.bottom() + 2))
    return room


def _place(box: QRectF, room: QRectF, align: str, w: float, h: float, many_lines: bool):
    """Put a w x h text where the original was, moved only as far as needed to stay inside the room."""
    x = {"left": box.left(), "right": box.right() - w}.get(align, box.center().x() - w / 2)
    y = box.top() if many_lines and h > box.height() and align == "left" else box.center().y() - h / 2
    x = max(room.left(), min(x, room.right() - w))
    y = max(room.top(), min(y, room.bottom() - h))
    return QRectF(x, y, w, h)


def fit(text: str, look, scale: float, base: QFont, others=(), largest=0) -> Placed:
    """Largest font, up to the original's size, that fits. A single line stays a single line if it can.
    `largest` is the size that similar texts already have."""
    box = _rect(look.box, scale)
    room = _keep_clear(_rect(look.room, scale).united(box), box, others)
    # Keep the side that the original lines up on, so lists and columns stay straight
    if look.align == "left":
        room.setLeft(box.left())
    elif look.align == "right":
        room.setRight(box.right())
    full = max(SMALLEST, round(look.size * scale))
    smallest = min(full, max(SMALLEST, round(full * SHRINK_TO)))
    sizes = sorted({max(smallest, round(full * (1 - i * 0.05))) for i in range(9)}, reverse=True)
    if largest:
        sizes = [largest] + [px for px in sizes if px < largest]
    font = QFont(base)
    single = len(look.lines) == 1 and not look.vertical
    flags = int(Qt.TextFlag.TextWordWrap)
    if single:
        for px in sizes:
            if px < full * 0.65 and room.height() > px * 2.6:
                break  # two larger lines read better than one tiny line
            font.setPixelSize(px)
            metrics = QFontMetricsF(font)
            w = metrics.horizontalAdvance(text) + 2
            if w <= room.width() and "\n" not in text:
                return Placed(text, look, px, _place(box, room, look.align, w, metrics.height(), False), True)
    between = (box.width() + room.width()) / 2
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
                    return Placed(text, look, px, _place(box, room, look.align, min(need.width() + 2, room.width()),
                                                         need.height(), True), True)
    font.setPixelSize(sizes[-1])
    need = QFontMetricsF(font).boundingRect(QRectF(0, 0, room.width(), 10000), flags, text)
    return Placed(text, look, sizes[-1], _place(box, room, look.align, max(need.width() + 2, 1), need.height(), True),
                  False)


def _alike(a, b):
    """Whether two texts should have the same size: the same style, and in one list, menu or row."""
    if abs(a.size - b.size) > 0.02 * a.size or a.color != b.color or a.vertical != b.vertical:
        return False
    x, y, slack = a.box, b.box, a.size * 0.6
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
    `before` is the last result: what was placed then stays exactly as it is, unless its look changed."""
    kept = {id(p.block): p for p in before}
    placed = {id(b): kept[id(b)] for b in blocks if id(b) in kept}
    if len(placed) == len(blocks):
        return [placed[id(b)] for b in blocks]
    originals = [(b, _rect(b.look.box, scale)) for b in blocks]

    def put(block, largest=0):
        others = [o for b, o in originals if b is not block] + \
                 [p.rect for key, p in placed.items() if key != id(block)]
        item = fit(block.translated, block.look, scale, base, others, largest)
        item.block = block
        if not item.fits:  # keep it on the screen at least
            item.rect.moveTop(max(bounds.top(), min(item.rect.top(), bounds.bottom() - item.rect.height())))
        placed[id(block)] = item

    new = []
    now = time.perf_counter()
    for group in _groups(blocks):
        waiting = [b for b in group if id(b) not in placed]
        if not waiting:
            continue
        # On the screen already: these don't change any more, unless they have only just appeared
        fixed = [b.font_px for b in group if b.font_px and now - b.shown_at > SETTLE_SIZE]
        if not fixed:
            waiting = group
        new += waiting
        # Until then a size may only go down, so that it settles without jumping back and forth
        size = min(fixed or [b.font_px for b in group if b.font_px], default=0)
        for block in waiting:
            put(block, (block.font_px or size) if fixed else size)
        if not fixed and len(waiting) > 1:
            # One size for all of them. A text with very little space may be smaller, but doesn't shrink the rest.
            full = max(SMALLEST, round(waiting[0].look.size * scale))
            full = min(full, size or full)
            size = min(full, max(min(placed[id(b)].font_px for b in waiting), round(full * GROUP_SHRINK_TO)))
            for block in waiting:
                if placed[id(block)].font_px != size:
                    put(block, size)
    for block in new:
        block.shown_at = block.shown_at or now
    _line_up([placed[id(b)] for b in new], [p for p in placed.values() if all(p.block is not b for b in new)])
    return [placed[id(b)] for b in blocks]


def _line_up(placed, fixed=()):
    """OCR boxes are a pixel or two off. Put texts that clearly share a row or a left edge exactly in line.
    `fixed` ones stay where they are, and the others follow them."""
    for row in (True, False):
        def usable(p):
            return p.fits and (len(p.look.lines) == 1 if row else p.look.align == "left")

        def middle(p):
            return p.rect.center().y() if row else p.rect.left()
        left_over = [p for p in placed if usable(p)]
        while left_over:
            first = left_over.pop(0)
            limit = max(2.0, first.font_px * 0.2)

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
    if not item.fits:
        color = QColor(*look.background)
        color.setAlpha(255 if look.patch is None else 215)
        painter.setBrush(color)
        painter.drawRoundedRect(item.rect.adjusted(-3, -1, 3, 1), 4, 4)


def paint_text(painter, item: Placed, base: QFont):
    font = QFont(base)
    font.setPixelSize(item.font_px)
    painter.setFont(font)
    option = QTextOption(ALIGN[item.look.align])
    option.setWrapMode(QTextOption.WrapMode.WordWrap)
    rect = item.rect.adjusted(-1, 0, 1, 2)
    if item.look.outline is not None:
        painter.setPen(QColor(*item.look.outline))
        o = max(1.0, item.font_px / 18)
        for dx, dy in ((-o, 0), (o, 0), (0, -o), (0, o), (-o * .7, -o * .7), (o * .7, -o * .7),
                       (-o * .7, o * .7), (o * .7, o * .7)):
            painter.drawText(rect.translated(QPointF(dx, dy)), item.text, option)
    painter.setPen(QColor(*item.look.color))
    painter.drawText(rect, item.text, option)
