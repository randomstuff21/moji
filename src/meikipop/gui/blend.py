# meikipop/gui/blend.py
"""Draws translations so they look like part of the original picture (the "Blend In" style).

translate/look.py has already found the colors, size, alignment and empty space. This file picks the
font size and line breaks, covers the original text and writes the translation on top.
"""
from dataclasses import dataclass

from PyQt6.QtCore import Qt, QPointF, QRectF
from PyQt6.QtGui import QColor, QFont, QFontMetricsF, QImage, QTextOption

SMALLEST = 11        # never smaller than this, in pixels
SHRINK_TO = 0.6      # and never below this part of the original's size
ALIGN = {"left": Qt.AlignmentFlag.AlignLeft, "center": Qt.AlignmentFlag.AlignHCenter,
         "right": Qt.AlignmentFlag.AlignRight}


@dataclass
class Placed:
    text: str
    look: object
    font_px: int
    rect: QRectF        # where the translation goes
    fits: bool          # False: it is longer than the empty space, so it needs its own background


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


def fit(text: str, look, scale: float, base: QFont, others=()) -> Placed:
    """Largest font, up to the original's size, that fits. A single line stays a single line if it can."""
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
    need = QFontMetricsF(font).boundingRect(QRectF(0, 0, room.width(), 10000), flags, text)
    return Placed(text, look, sizes[-1], _place(box, room, look.align, max(need.width() + 2, 1), need.height(), True),
                  False)


def arrange(blocks, scale: float, base: QFont, bounds: QRectF):
    """Place every translation, so that none covers another one or text that isn't translated yet."""
    originals = [(b, _rect(b.look.box, scale)) for b in blocks]
    placed = []
    for block, box in originals:
        others = [o for b, o in originals if b is not block] + [p.rect for p in placed]
        item = fit(block.translated, block.look, scale, base, others)
        if not item.fits:  # keep it on the screen at least
            item.rect.moveTop(max(bounds.top(), min(item.rect.top(), bounds.bottom() - item.rect.height())))
        placed.append(item)
    _line_up(placed)
    return placed


def _line_up(placed):
    """OCR boxes are a pixel or two off. Put texts that clearly share a row or a left edge exactly in line."""
    for row in (True, False):
        left_over = [p for p in placed if p.fits and (len(p.look.lines) == 1 if row else p.look.align == "left")]
        while left_over:
            first = left_over.pop(0)
            def middle(p):
                return p.rect.center().y() if row else p.rect.left()
            limit = max(2.0, first.font_px * 0.2)
            group = [first] + [p for p in left_over if abs(middle(p) - middle(first)) <= limit
                               and abs(p.font_px - first.font_px) <= max(1, first.font_px * 0.1)]
            left_over = [p for p in left_over if all(p is not g for g in group)]
            if len(group) > 1:
                target = sorted(middle(p) for p in group)[len(group) // 2]
                size = min(p.font_px for p in group)
                for p in group:
                    if row:
                        p.rect.translate(0, target - middle(p))
                        p.font_px = size
                    else:
                        p.rect.translate(target - middle(p), 0)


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
        for x0, y0, x1, y1 in look.lines:
            painter.drawRect(_rect((x0 - look.pad, y0 - look.pad, x1 + look.pad, y1 + look.pad), scale))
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
