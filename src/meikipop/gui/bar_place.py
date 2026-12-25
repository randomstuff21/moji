# meikipop/gui/bar_place.py
"""Where the control bar is. All rectangles are in Qt's logical pixels, and are the visible bar without its shadow.

It is saved as a monitor and a share of the free space there. So it is still in the same place after a restart, with
another scaling or resolution, and also when the bar gets wider because a language has a longer name."""
from typing import NamedTuple

from PyQt6.QtCore import QPoint, QRect, QSize

GAP = 10    # between the bar and an edge that it snapped to
SNAP = 14   # closer than this to an edge or the middle, it goes there by itself
EDGES = ("top", "left", "right", "bottom")


class Place(NamedTuple):
    monitor: str      # its name, such as "DELL U2720Q"
    origin: tuple     # where that monitor is on the desktop: two monitors may have the same name
    across: float     # 0 is at the left edge, 1 at the right
    down: float


def to_text(place: Place) -> str:
    x, y = place.origin
    return f"{place.across:.5f},{place.down:.5f},{x},{y},{' '.join(place.monitor.split())}"


def from_text(text: str):
    """None if nothing was saved, or something that can't be used."""
    try:
        across, down, x, y, monitor = text.split(",", 4)
        place = Place(monitor, (int(x), int(y)), float(across), float(down))
    except ValueError:
        return None
    return place if 0 <= place.across <= 1 and 0 <= place.down <= 1 else None


def find_screen(place: Place, screens):
    """The monitor that the bar was on, or None if it isn't connected."""
    named = [s for s in screens if " ".join(s.name().split()) == place.monitor]
    return next((s for s in named if (s.geometry().x(), s.geometry().y()) == place.origin), named[0] if named else None)


def usual(area: QRect, size: QSize) -> QRect:
    """Before anyone moved it: at the top, in the middle."""
    return QRect(QPoint(area.center().x() - size.width() // 2, area.top() + GAP), size)


def rect_at(place: Place, area: QRect, size: QSize) -> QRect:
    free = area.width() - size.width(), area.height() - size.height()
    corner = QPoint(area.left() + round(place.across * free[0]), area.top() + round(place.down * free[1]))
    return kept_inside(QRect(corner, size), area)


def place_of(rect: QRect, screen, area: QRect) -> Place:
    def share(at, free):
        return min(max(at / free, 0.0), 1.0) if free > 0 else 0.0
    origin = screen.geometry().topLeft()
    return Place(" ".join(screen.name().split()), (origin.x(), origin.y()),
                 share(rect.left() - area.left(), area.width() - rect.width()), share(rect.top() - area.top(), area.height() - rect.height()))


def kept_inside(rect: QRect, area: QRect) -> QRect:
    x = max(area.left(), min(rect.left(), area.right() - rect.width() + 1))
    y = max(area.top(), min(rect.top(), area.bottom() - rect.height() + 1))
    return QRect(QPoint(x, y), rect.size())


def snapped(rect: QRect, area: QRect) -> QRect:
    """A little pull towards the edges and the middle."""
    def pulled(at, *goals):
        goal = min(goals, key=lambda g: abs(g - at))
        return goal if abs(goal - at) <= SNAP else at
    x = pulled(rect.left(), area.left() + GAP, area.right() - GAP - rect.width() + 1, area.center().x() - rect.width() // 2)
    y = pulled(rect.top(), area.top() + GAP, area.bottom() - GAP - rect.height() + 1)
    return QRect(QPoint(x, y), rect.size())


def nearest_edge(rect: QRect, area: QRect) -> str:
    distance = dict(top=rect.top() - area.top(), left=rect.left() - area.left(),
                    right=area.right() - rect.right(), bottom=area.bottom() - rect.bottom())
    return min(EDGES, key=distance.get)


def tab_rect(rect: QRect, area: QRect, size: QSize) -> QRect:
    """Where the tab of a hidden bar goes: to the nearest edge, next to where the bar was. `size` is for the top edge."""
    edge = nearest_edge(rect, area)
    if edge in ("left", "right"):
        size = size.transposed()
    tab = QRect(QPoint(0, 0), size)
    tab.moveCenter(rect.center())
    move = {"top": lambda: tab.moveTop(area.top()), "bottom": lambda: tab.moveBottom(area.bottom()),
            "left": lambda: tab.moveLeft(area.left()), "right": lambda: tab.moveRight(area.right())}
    move[edge]()
    return kept_inside(tab, area)
