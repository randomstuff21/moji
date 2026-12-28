# meikipop/gui/symbols.py
"""The small line icons of the bar and Settings. They are drawn instead of loaded, so they are sharp at any size and match
every theme. Each fits into 16 x 16 pixels."""
import math

from PyQt6.QtCore import QPointF, QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap


def draw_symbol(painter, kind, center, color):
    pen = QPen(QColor(color), 1.5)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    lines = {"up": [[(-4.5, 2.3), (0, -2.3), (4.5, 2.3)]],
             "down": [[(-4.5, -2.3), (0, 2.3), (4.5, -2.3)]],
             "left": [[(2.3, -4.5), (-2.3, 0), (2.3, 4.5)]],
             "right": [[(-2.3, -4.5), (2.3, 0), (-2.3, 4.5)]],
             "small down": [[(-3.7, -1.9), (0, 1.9), (3.7, -1.9)]],
             "arrow": [[(-6, 0), (6, 0)], [(2, -4), (6, 0), (2, 4)]]}
    path = QPainterPath()

    def add(*points):
        path.moveTo(center + QPointF(*points[0]))
        for point in points[1:]:
            path.lineTo(center + QPointF(*point))
    if kind == "gear":
        teeth, points = 8, []
        for i in range(teeth):
            for offset, radius in ((-0.30, 5.7), (-0.19, 7.6), (0.19, 7.6), (0.30, 5.7)):
                angle = 2 * math.pi * (i + offset) / teeth
                points.append(center + QPointF(math.sin(angle), -math.cos(angle)) * radius)
        path.moveTo(points[0])
        for point in points[1:]:
            path.lineTo(point)
        path.closeSubpath()
        path.addEllipse(center, 2.5, 2.5)
    elif kind == "opacity":  # a circle that is half filled
        half = QPainterPath(center + QPointF(0, -5.6))
        half.arcTo(QRectF(center.x() - 5.6, center.y() - 5.6, 11.2, 11.2), 90, 180)
        half.closeSubpath()
        painter.fillPath(half, QColor(color))
        path.addEllipse(center, 5.6, 5.6)
    elif kind == "screen":  # a monitor on its stand
        path.addRoundedRect(QRectF(center.x() - 7.5, center.y() - 6.5, 15, 10), 1.8, 1.8)
        add((-3.5, 6.7), (3.5, 6.7))
        add((0, 3.7), (0, 6.5))
    elif kind == "window":  # with its title bar
        path.addRoundedRect(QRectF(center.x() - 7, center.y() - 6, 14, 12), 1.8, 1.8)
        add((-6.8, -2.4), (6.8, -2.4))
    elif kind == "region":  # the corners of a box that is being drawn
        for x in (-1, 1):
            for y in (-1, 1):
                add((7 * x, 2.6 * y), (7 * x, 6 * y), (3.6 * x, 6 * y))
    elif kind == "sliders":
        for y, knob in ((-4.5, 2.5), (0, -3), (4.5, 1)):
            add((-6.5, y), (knob - 2, y))
            add((knob + 2, y), (6.5, y))
            path.addEllipse(center + QPointF(knob, y), 1.8, 1.8)
    elif kind == "translate":  # two speech bubbles, one behind the other
        path.addRoundedRect(QRectF(center.x() - 7.5, center.y() - 6.5, 10, 8), 2, 2)
        add((4.7, -2.5), (5.6, -2.5), (7.2, -1), (7.2, 4.5), (5.8, 5.8), (0, 5.8), (-2, 3.9))
    elif kind == "word":  # a magnifying glass over a line of text
        path.addEllipse(center + QPointF(-1, -1), 5, 5)
        add((2.8, 2.8), (6.6, 6.6))
        add((-3.2, -1), (1.2, -1))
    elif kind == "keyboard":
        path.addRoundedRect(QRectF(center.x() - 7.5, center.y() - 5, 15, 10), 2, 2)
        for x in (-4.2, -1.4, 1.4, 4.2):
            add((x, -1.8), (x + 0.1, -1.8))
        add((-3, 2), (3, 2))
    elif kind == "download":
        add((0, -6.5), (0, 2.2))
        add((-3.6, -1.2), (0, 2.4), (3.6, -1.2))
        add((-6.5, 3.5), (-6.5, 6.5), (6.5, 6.5), (6.5, 3.5))
    elif kind == "info":
        path.addEllipse(center, 6.8, 6.8)
        add((0, -0.4), (0, 3.4))
        add((0, -3.2), (0.1, -3.2))
    elif kind == "pause":
        for x in (-2.5, 2.5):
            path.moveTo(center + QPointF(x, -4))
            path.lineTo(center + QPointF(x, 4))
    elif kind == "play":
        path.moveTo(center + QPointF(-3, -4))
        path.lineTo(center + QPointF(4, 0))
        path.lineTo(center + QPointF(-3, 4))
        path.closeSubpath()
        painter.setBrush(QColor(color))
    else:
        for line in lines[kind]:
            add(*line)
    painter.drawPath(path)


def symbol_icon(kind, color, chosen=None, size=20) -> QIcon:
    """For lists and menus. `chosen` is its color while its entry is selected."""
    icon = QIcon()
    for mode, c in ((QIcon.Mode.Normal, color), (QIcon.Mode.Selected, chosen or color)):
        for ratio in (1, 1.25, 1.5, 2):
            picture = QPixmap(QSize(round(size * ratio), round(size * ratio)))
            picture.setDevicePixelRatio(ratio)
            picture.fill(Qt.GlobalColor.transparent)
            painter = QPainter(picture)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            draw_symbol(painter, kind, QPointF(size / 2, size / 2), c)
            painter.end()
            icon.addPixmap(picture, mode)
    return icon
