# meikipop/gui/translate_overlay.py
"""What translate mode shows on screen.

Two styles:
  - "inplace": each translation is drawn right on top of its original text (like Google Lens), either
    blended into the picture (see blend.py) or in a solid box.
  - "box": one box with all the text, just under (or above) the dragged region.
Clicks pass straight through both, and on Windows they're hidden from screenshots so Moji
never reads its own English back in.

On Windows, the translations in place lie directly above the window that their text is in, and not above everything: see
utils/window_order.py. If the texts of a whole screen are in several windows, each window gets an overlay of its own.
"""
import html
import logging
import math
import os
import sys
import time

from PyQt6.QtCore import Qt, QObject, pyqtSignal, QRect, QRectF, QSize, QTimer, QPoint
from PyQt6.QtGui import QCursor
from PyQt6.QtGui import QColor, QFont, QPainter, QFontMetricsF, QRegion, QTextOption
from PyQt6.QtWidgets import QWidget, QLabel, QVBoxLayout, QApplication

from meikipop.config.config import config
from meikipop.gui import blend, dialogs
from meikipop.gui.ui_theme import CARD_RADIUS
from meikipop.translate.engines import MicrosoftFree, Offline
from meikipop.translate.offline import MODELS, offline_translator
from meikipop.utils.slow_looks import say
from meikipop.utils.downloads import InUse, moji_files, readable_size
from meikipop.utils import window_order
from meikipop.utils.followed_window import followed_window

logger = logging.getLogger(__name__)

GAP = 6
MIN_FONT_PX = 10
WINDOW_FLAGS = (Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool |
                Qt.WindowType.WindowTransparentForInput | Qt.WindowType.WindowDoesNotAcceptFocus)
IN_ORDER = sys.platform == "win32"  # translations lie above their own window instead of above everything
RECORDABLE = "MOJI_RECORDABLE" in os.environ  # for the tests, which record what is on the screen
STILL_AFTER = 90      # milliseconds without moving until a window counts as put down. Its translations come back then
ORDER_EVERY = 40      # milliseconds between two looks at the order of the windows, in case Windows didn't tell about a change
BEHIND_FOR = 0.3        # seconds that translations may stay behind their own window, where nobody sees them, before they are hidden
SOON_EVERY, SOON_TRIES = 4, 50  # the same right after it did not work, and how many times


def physical_to_logical(rect: dict) -> QRect:
    """Convert a screenshot (physical pixel) rect to Qt's logical coordinates."""
    x, y, w, h = rect["left"], rect["top"], rect["width"], rect["height"]
    for screen in QApplication.screens():
        geo, ratio = screen.geometry(), screen.devicePixelRatio()
        if geo.x() <= x < geo.x() + geo.width() * ratio and geo.y() <= y < geo.y() + geo.height() * ratio:
            return QRect(int(geo.x() + (x - geo.x()) / ratio), int(geo.y() + (y - geo.y()) / ratio),
                         int(w / ratio), int(h / ratio))
    return QRect(x, y, w, h)


def exact_corner(rect: dict):
    """Where a window for this area has to start, in Qt's units, and how many pixels right of and below that the area begins.
    Qt can only put a window on whole units. At 150% every other one is between two pixels, and then Qt moves the window to the
    next pixel when it is painted, so all translations would jump. The next unit up and left that is a whole pixel never moves."""
    x, y = rect["left"], rect["top"]
    for screen in QApplication.screens():
        geo, ratio = screen.geometry(), screen.devicePixelRatio()
        if geo.x() <= x < geo.x() + geo.width() * ratio and geo.y() <= y < geo.y() + geo.height() * ratio:
            corner = []
            for away in (x - geo.x(), y - geo.y()):
                last = math.floor(away / ratio + 0.001)
                exact = next((u for u in range(last, max(-1, last - 20), -1) if abs(u * ratio - round(u * ratio)) < 0.001), last)
                corner.append((exact, away - round(exact * ratio)))
            (across, dx), (down, dy) = corner
            return QPoint(geo.x() + across, geo.y() + down), (dx, dy)
    return QPoint(x, y), (0, 0)


def scaling_at(rect: dict) -> float:
    """How many pixels one of Qt's units has there: 1.5 on a screen that is set to 150%."""
    x, y = rect["left"], rect["top"]
    for screen in QApplication.screens():
        geo, ratio = screen.geometry(), screen.devicePixelRatio()
        if geo.x() <= x < geo.x() + geo.width() * ratio and geo.y() <= y < geo.y() + geo.height() * ratio:
            return ratio
    return 1.0


def screen_number_at(pos: QPoint) -> int:
    """The number of the screen at a point in Qt's coordinates, as screenshots count them (from 1)."""
    from meikipop.translate.worker import mss
    geo_screen = QApplication.screenAt(pos) or QApplication.primaryScreen()
    geo, ratio = geo_screen.geometry(), geo_screen.devicePixelRatio()
    px, py = geo.x() + (pos.x() - geo.x()) * ratio, geo.y() + (pos.y() - geo.y()) * ratio
    with mss.mss() as sct:
        return next((i for i, m in enumerate(sct.monitors) if i and m["left"] <= px < m["left"] + m["width"]
                     and m["top"] <= py < m["top"] + m["height"]), 1)


def hide_from_screen_capture(widget: QWidget, hidden=True):
    """Windows 10 2004+: keep this window out of screenshots (but visible to you)."""
    if sys.platform != "win32" or RECORDABLE:
        return
    try:
        import ctypes
        WDA_EXCLUDEFROMCAPTURE = 0x11
        ctypes.windll.user32.SetWindowDisplayAffinity(int(widget.winId()), WDA_EXCLUDEFROMCAPTURE if hidden else 0)
    except Exception as e:
        logger.warning(f"Could not hide translate overlay from capture: {e}")


def _theme_colors(opaque=False):
    bg = QColor(config.color_background)
    bg.setAlpha(255 if opaque else config.background_opacity)  # in-place must fully cover the original
    return bg, QColor(config.color_foreground), QColor(config.color_highlight_reading)


class InPlaceOverlay(QWidget):
    """Covers the whole translate area; paints each translation over its original text."""

    def __init__(self):
        super().__init__()
        self.setWindowFlags(WINDOW_FLAGS & ~Qt.WindowType.WindowStaysOnTopHint if IN_ORDER else WINDOW_FLAGS)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.blocks = []
        self.placed = []  # Blend In style: where and how large each translation is drawn
        self.boxes = []   # Solid Box style: (block, font size, rect)
        self.scale = 1.0
        self._style = None  # the font the translations were placed with
        self._capture_hidden = False
        self.keep_clear = QRect()  # where the control bar is
        self.area = None        # what it covers, in pixels of the screen
        self.inner = QSize()    # how large that is in Qt's units
        self.shift = 0, 0       # how many pixels from the corner of this window it begins, see exact_corner()
        self.host = None        # the window that these texts are in. None: unknown, so it is above everything
        self.host_frame = None  # where that was when the texts were there
        self.siblings = ()      # Moji's other overlays, which may be right next to it in the order of the windows
        self.behind_since = 0.0  # its window came up over it, and Windows did not put it back in front yet
        self.follows_move = False  # its own window moves. The translations in other windows stay where they are meanwhile
        self.parked = False     # nothing can be seen of it for now, because its window moves or is gone

    @staticmethod
    def _is_real():
        return IN_ORDER and QApplication.platformName() == "windows"

    def show_blocks(self, area: dict, blocks: list, host=None, host_frame=None):
        """`host`: the window that the texts are in, `host_frame`: where that was when they were read."""
        self.blocks = blocks
        ratio = scaling_at(area)
        # Never smaller than the area, and the scale is exact, so that nothing is a pixel off at the far end
        size = QSize(math.ceil(area["width"] / ratio - 0.001), math.ceil(area["height"] / ratio - 0.001))
        scale, style = 1 / ratio, (blend.overlay_font().toString(), config.translate_font_size)
        if self.inner != size or self.scale != scale or self._style != style:
            self.placed, self.boxes = [], []  # nothing is where it was
            for b in blocks:
                b.spot.rect = ()
        moved = self.area is None or self.inner != size or (self.area["left"], self.area["top"]) != (area["left"], area["top"])
        self.area, self.inner, self.scale, self._style = dict(area), size, scale, style
        if moved:
            self._go_there()
        real = [b for b in blocks if b.translated and not b.translated.startswith("⚠")]
        self.placed = blend.arrange([b for b in real if b.look], self.scale, blend.overlay_font(),
                                    QRectF(0, 0, size.width(), size.height()), self.placed)
        for item in self.placed:
            self._remember(item.block, item.font_px, item.rect, item.fits, blend.covered_area(item, self.scale))
        self._arrange_boxes([b for b in real if not b.look])
        self.host, self.host_frame = host, host_frame
        fresh = not self.isVisible()
        if fresh:
            self._cloak(True)  # until it is painted and in its place
        self.show()
        if not self._capture_hidden:
            hide_from_screen_capture(self)
            self._capture_hidden = True
        if self._is_real():
            self._place_exactly()
        if fresh or self.parked:
            self.repaint()
            self.unpark()
        else:
            self.put_in_order()
            self.update()

    def _go_there(self):
        corner, self.shift = exact_corner(self.area)
        size = QSize(*(math.ceil((self.area[side] + away) * self.scale - 0.001) for side, away in zip(("width", "height"), self.shift)))
        self.setGeometry(QRect(corner, size))

    def _place_exactly(self):
        window_order.place(int(self.winId()), self.area["left"] - self.shift[0], self.area["top"] - self.shift[1])

    def _cloak(self, hidden):
        if self._is_real():
            window_order.cloak(int(self.winId()), hidden)

    def park(self):
        """Out of sight at once, but everything stays as it is."""
        if not self.parked:
            self.parked = True
            self._cloak(True)

    def unpark(self):
        self.parked = not self.put_in_order()
        self._cloak(self.parked)

    def put_in_order(self) -> bool:
        """Directly above the window that the texts are in, so whatever is in front of that is in front of this too."""
        if not self._is_real():
            return True
        host = self.host or window_order.TOPMOST
        if host == window_order.TOPMOST:
            self.raise_()
            return True
        if window_order.put_directly_above(int(self.winId()), host, self.siblings):
            self.behind_since = 0.0
            return True
        if not self.parked and window_order.is_behind(int(self.winId()), host):
            # The game just came up over it, so it can't lie on anything. To hide it and show it again would only take longer
            self.behind_since = self.behind_since or time.perf_counter()
            if time.perf_counter() - self.behind_since < BEHIND_FOR:
                return False
        if not self.parked:
            self.park()
        return False

    def move_to(self, area: dict):
        """Its window was put down somewhere else."""
        self.area, before = dict(area), self.shift
        self._go_there()
        if self._is_real():
            self._place_exactly()
        if self.shift != before:
            self.repaint()

    def setVisible(self, visible):
        # Windows keeps the last picture of a hidden window and shows it again until a new one is painted
        if not visible and self.isVisible():
            self._cloak(True)
            blocks, self.blocks = self.blocks, []
            self.repaint()
            self.blocks = blocks
        super().setVisible(visible)

    def _remember(self, block, px, rect, fits, drawn):
        """So that the translation stays right there for as long as its text does."""
        spot, block.font_px = block.spot, px
        if not spot.rect or spot.text != block.translated:
            spot.text, spot.px, spot.fits, spot.drawn = block.translated, px, fits, tuple(drawn)
            spot.rect = tuple(v / self.scale for v in rect.getRect())
            if look := getattr(block, "look", None):
                x, y, w, h = spot.rect
                say("placed", len(block.original), "characters", look.align, "text", look.ink or look.box, "room", look.room, "at",
                    tuple(round(v) for v in (x, y, x + w, y + h)), "size", px, "" if look.patch is None else "patch",
                    "" if len(look.lines) == 1 else look.lines)

    def _clip(self, painter, block):
        """Don't draw over a window or menu that is in front of the text's surroundings."""
        free = QRegion(QRect(QPoint(0, 0), self.inner))
        for x0, y0, x1, y1 in block.clip if block is not None else ():
            free -= QRegion(QRectF(x0 * self.scale, y0 * self.scale, (x1 - x0) * self.scale,
                                   (y1 - y0) * self.scale).toAlignedRect())
        painter.setClipRegion(free)  # never setClipping(False) instead: after that, Qt draws text outside the next region

    def _arrange_boxes(self, blocks):
        """Solid Box style: similar texts get the same font size, and what is already shown stays as it is."""
        kept = {id(b): (b, b.spot.px, QRectF(*(v * self.scale for v in b.spot.rect))) for b in blocks
                if b.spot.rect and b.spot.text == b.translated}
        pad, W, H, base = 3, self.inner.width(), self.inner.height(), blend.overlay_font()

        def put(b, largest):
            rect = QRectF(b.x * W - pad, b.y * H - pad, max(b.w * W, 40) + 2 * pad, b.h * H + 2 * pad)
            font, fitted = self._fit_font(b.translated, rect.adjusted(pad, pad, -pad, -pad), base,
                                          max(W - 2 * pad, 40), largest, 1.35)
            kept[id(b)] = b, font.pixelSize(), rect.united(fitted.adjusted(-pad, -pad, pad, pad))

        def alike(a, b):
            return max(a.size, b.size) <= 1.2 * max(min(a.size, b.size), 1)
        new = [b for b in blocks if id(b) not in kept]
        for b in new:
            if id(b) in kept:
                continue
            shown = [kept[id(o)][1] for o in blocks if id(o) in kept and alike(o, b)]
            group = [o for o in new if id(o) not in kept and alike(o, b)]
            size = b.font_px or min(shown, default=0) or config.translate_font_size
            for o in group:
                put(o, size)
            if not shown and len(group) > 1:
                size = max(min(kept[id(o)][1] for o in group), round(size * blend.GROUP_SHRINK_TO))
                for o in group:
                    put(o, size)
        self.boxes = [kept[id(b)] for b in blocks]
        for b, size, rect in self.boxes:
            self._remember(b, size, rect, True, (int(v / self.scale) for v in rect.getCoords()))

    def _fit_font(self, text, rect: QRectF, base: QFont, max_w: float, largest: int, widen: float):
        """Pick a legible font size; widen short boxes slightly before shrinking text."""
        size = largest
        font = QFont(base)
        target_w = min(rect.width() * widen, max_w)
        probe_rect = QRectF(rect.x(), rect.y(), target_w, rect.height())
        while size > MIN_FONT_PX:
            font.setPixelSize(size)
            needed = QFontMetricsF(font).boundingRect(probe_rect, int(Qt.TextFlag.TextWordWrap), text)
            if needed.height() <= rect.height() + 4 and needed.width() <= target_w + 2:
                cx = rect.center().x()
                box_w = min(max(rect.width(), needed.width() + 4), target_w)
                left = max(0.0, min(cx - box_w / 2, max_w - box_w))
                return font, QRectF(left, rect.y(), box_w, max(rect.height(), needed.height()))
            size -= 1
        font.setPixelSize(MIN_FONT_PX)
        needed = QFontMetricsF(font).boundingRect(probe_rect, int(Qt.TextFlag.TextWordWrap), text)
        box_w = min(max(rect.width(), needed.width() + 4), target_w)
        left = max(0.0, min(rect.center().x() - box_w / 2, max_w - box_w))
        return font, QRectF(left, rect.y(), box_w, max(rect.height(), needed.height()))

    def paintEvent(self, event):
        if not self.blocks:
            return
        painter = QPainter(self)
        painter.translate(self.shift[0] * self.scale, self.shift[1] * self.scale)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        bg, fg, accent = _theme_colors(opaque=True)
        base = blend.overlay_font()
        W = self.inner.width()
        pad = 3
        option = QTextOption()
        option.setWrapMode(QTextOption.WrapMode.WordWrap)
        errors = [b.translated for b in self.blocks if b.translated.startswith("⚠")]
        if errors:  # show problems as one banner at the top of the area, not squeezed into a label
            banner_w = min(620, W - 20)
            rect = QRectF((W - banner_w) / 2, 12, banner_w, 10)
            font = QFont(base)
            font.setPixelSize(max(config.translate_font_size - 2, 12))
            inner = QFontMetricsF(font).boundingRect(QRectF(0, 0, banner_w - 24, 1000),
                                                     int(Qt.TextFlag.TextWordWrap), errors[0])
            rect.setHeight(inner.height() + 20)
            bar = QRectF(self.keep_clear.translated(-self.pos()))
            if rect.intersects(bar):
                rect.moveTop(bar.bottom() + 10)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(bg)
            painter.drawRoundedRect(rect, 8, 8)
            painter.setFont(font)
            painter.setPen(QColor("#FFB4A8"))
            painter.drawText(rect.adjusted(12, 10, -12, -10), errors[0], option)
        for item in self.placed:
            self._clip(painter, item.block)
            blend.paint_cover(painter, item, self.scale)
        for item in self.placed:  # after all covers, so no cover can hide a translation
            self._clip(painter, item.block)
            blend.paint_text(painter, item, base)
        for b, size, rect in self.boxes:
            self._clip(painter, b)
            font = QFont(base)
            font.setPixelSize(size)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(bg)
            painter.drawRoundedRect(rect, 4, 4)
            painter.setFont(font)
            painter.setPen(fg)
            align = Qt.AlignmentFlag.AlignCenter if ("\n" not in b.translated and len(b.translated) <= 28) \
                else (Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
            text_opt = QTextOption(option)
            text_opt.setAlignment(align)
            painter.drawText(rect.adjusted(pad, pad, -pad, -pad), b.translated, text_opt)
        painter.end()


class BoxOverlay(QWidget):
    """One box with the whole translation, under (or above) the region."""

    def __init__(self):
        super().__init__()
        self.setWindowFlags(WINDOW_FLAGS)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.frame = QWidget(self)
        self.label = QLabel(self.frame)
        self.label.setWordWrap(True)
        self.label.setTextFormat(Qt.TextFormat.RichText)
        inner = QVBoxLayout(self.frame)
        inner.setContentsMargins(14, 9, 14, 10)
        inner.addWidget(self.label)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self.frame)
        self.apply_style()

    def apply_style(self):
        bg, _, accent = _theme_colors()
        self.frame.setStyleSheet(
            f"background-color: rgba({bg.red()},{bg.green()},{bg.blue()},{bg.alpha()});"
            f"border-radius: {CARD_RADIUS}px; border: 1px solid {accent.name()};")
        self.label.setStyleSheet("border: none; background: transparent;")
        font = blend.overlay_font()
        font.setPixelSize(config.translate_font_size)
        self.label.setFont(font)

    def setVisible(self, visible):
        # Windows keeps the last picture of a hidden window and shows it again until a new one is painted
        if not visible and self.isVisible():
            self.frame.hide()
            self.repaint()
        super().setVisible(visible)

    def show_blocks(self, area: dict, blocks: list):
        self.frame.show()
        original = "\n".join(b.original for b in blocks)
        translated = "\n".join(b.translated for b in blocks)
        parts = []
        if config.translate_show_original:
            parts.append(f'<div style="color:{config.color_highlight_reading}; font-size:'
                         f'{max(config.translate_font_size - 4, 10)}px;">'
                         f'{html.escape(original).replace(chr(10), "<br>")}</div>')
        parts.append(f'<div style="color:{config.color_foreground};">'
                     f'{html.escape(translated).replace(chr(10), "<br>")}</div>')
        self.label.setText("".join(parts))

        region = physical_to_logical(area)
        width = max(region.width(), 320)
        self.setFixedWidth(width)
        self.adjustSize()
        height = self.sizeHint().height()
        self.setFixedHeight(height)

        screen = QApplication.screenAt(region.center()) or QApplication.primaryScreen()
        bounds = screen.geometry()
        x = min(max(region.left(), bounds.left()), bounds.right() - width)
        y = region.bottom() + GAP
        if y + height > bounds.bottom():  # no room below the region: put it above
            y = max(region.top() - GAP - height, bounds.top())
        self.move(x, y)
        self.show()


class ModeLabel(QWidget):
    """Small pill in the top-right corner that says which mode Moji is in."""

    def __init__(self, mode_name):
        super().__init__()
        self.mode_name = mode_name  # function that returns the current mode's name
        self.status = ""  # stays visible until cleared, e.g. a download in progress
        self.setWindowFlags(WINDOW_FLAGS)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.label = QLabel(self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.label)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.settle)
        self._capture_hidden = False

    def set_status(self, text: str, stays: bool):
        self.status = text if stays else ""
        if text and not stays:
            self.flash(text, 8000)
        else:
            self.settle()

    def settle(self):
        """Go back to what should be visible when nothing is being announced."""
        if self.status:
            self.flash(self.status, None)
        elif config.always_show_mode_label:
            self.flash(self.mode_name(), None)
        else:
            self.timer.stop()
            self.hide()

    def flash(self, text: str, duration=2500):
        """Show the text for `duration` milliseconds, or until something replaces it if None."""
        bg, fg, accent = _theme_colors(opaque=True)
        self.label.setText(f'<span style="color:{accent.name()};">●</span>&nbsp; Moji · {html.escape(text)}')
        self.label.setStyleSheet(
            f"background: rgba({bg.red()},{bg.green()},{bg.blue()},235); color: {fg.name()};"
            f"border: 1px solid {accent.name()}; border-radius: 12px; padding: 6px 14px; font-size: 13px;")
        self.adjustSize()
        screen = QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
        geo = screen.availableGeometry()
        self.move(geo.right() - self.width() - 16, geo.top() + 16)
        self.show()
        if not self._capture_hidden:
            hide_from_screen_capture(self)
            self._capture_hidden = True
        if duration is None:
            self.timer.stop()
        else:
            self.timer.start(duration)


class TranslateController(QObject):
    """Glue between the worker thread, the overlays, hotkeys, the tray and hover lookups."""
    toggle_requested = pyqtSignal()
    region_requested = pyqtSignal()
    cycle_requested = pyqtSignal()
    bar_requested = pyqtSignal()    # the hotkey that hides or shows the control bar
    bar_opacity_changed = pyqtSignal(int)  # percent, chosen on the bar itself
    bar_opacity_previewed = pyqtSignal(object)  # percent while the slider in Settings is moved, None when it is closed
    peek_changed = pyqtSignal(bool)  # the key that shows the original went down or up
    state_changed = pyqtSignal()    # the tray and the control bar update what they show
    overlay_shown = pyqtSignal()    # translations came up in front of everything

    def __init__(self, worker, shared_state=None):
        super().__init__()
        self.worker = worker
        self.shared_state = shared_state
        self.inplace = InPlaceOverlay()
        self.box = BoxOverlay()
        self.more = {}  # window -> its own overlay, if the texts are in several windows
        self._listener = None  # hears from Windows when a window moves or another one comes to the front
        self._put_down = QTimer(self, singleShot=True, interval=STILL_AFTER)
        self._put_down.timeout.connect(self._windows_stand_still)
        self._order_timer = QTimer(self, interval=ORDER_EVERY)
        self._soon = 0  # how many more times to look much more often
        self._order_timer.timeout.connect(self._check_order)
        worker.signals.result.connect(self._on_result)
        worker.signals.notice.connect(lambda text: self.mode_label.flash(text, 10000))
        worker.signals.slow.connect(self.offer_lighter)
        worker.signals.page_was_slow.connect(self.offer_online)
        self.toggle_requested.connect(self.toggle)
        self.region_requested.connect(self.select_region)
        self.cycle_requested.connect(self.cycle_mode)
        self.mode_label = ModeLabel(self.mode_name)
        self.peek_changed.connect(self._peek)
        self._latest = None  # (area, translations) that belong on the screen now
        self._hotkey_handles = []
        self._held_hotkeys = set()  # already fired, and not released yet
        self._release_hook = None
        self._last_hotkey_time = 0.0
        self._asking = False
        self._used_level = offline_translator.level()  # to notice a switch to another model
        self._progress_timer = QTimer(self)
        self._progress_timer.setInterval(1000)
        self._progress_timer.timeout.connect(self._show_download_progress)
        self.register_hotkeys()
        QTimer.singleShot(0, self._check_offline)  # translation may still be on from last time

    def _hotkey_ready(self) -> bool:
        import time
        now = time.monotonic()
        if now - self._last_hotkey_time < 0.4:
            return False
        self._last_hotkey_time = now
        return True

    def hide_all(self):
        self._latest = None
        self._hide_in_place()
        self.box.hide()

    def _use_box(self):
        return config.translate_area == "region" and config.translate_display == "box"

    def _on_result(self, area, blocks):
        if not config.translate_enabled or not config.is_enabled or not blocks:
            self.hide_all()
            return
        self._latest = area, blocks
        if config.peeking and not self._use_box():
            self._hide_in_place()
            return  # it comes up when the key is released
        if self._use_box():
            was_visible = self.box.isVisible()
            self._hide_in_place()
            self.box.show_blocks(area, blocks)
        else:
            was_visible = self.inplace.isVisible()
            self.box.hide()
            self._show_in_place(area, blocks)
        if not was_visible:
            self.overlay_shown.emit()

    def _peek(self, on: bool):
        """The text itself is still watched meanwhile. So afterwards every translation is where and what it was, and
        what is gone or new by then is right too."""
        if on and not self._use_box():
            self._hide_in_place()
        elif not on and self._latest:
            self._on_result(*self._latest)

    # ---- translations in place lie directly above the window that their text is in ----

    def _overlays(self) -> list:
        return [self.inplace, *self.more.values()]

    def _hide_in_place(self):
        self._order_timer.stop()
        for overlay in self._overlays():
            overlay.hide()

    def _show_in_place(self, area, blocks):
        if not self.inplace._is_real():
            self.inplace.show_blocks(area, blocks)
            return
        if self._listener is None:
            self._listener = window_order.Listener(self._window_changed)
        chosen, groups = followed_window.id if config.translate_area == "window" else None, {}
        for b in blocks:
            groups.setdefault(chosen or b.host, []).append(b)
        if None in groups and len(groups) > 1:  # a message to the user goes with the others
            groups[max((h for h in groups if h), key=lambda h: len(groups[h]))][:0] = groups.pop(None)
        main = self.inplace.host if self.inplace.host in groups else \
            max((h for h in groups if h not in self.more), key=lambda h: len(groups[h]), default=next(iter(groups)))
        for host in [h for h in self.more if h == main or h not in groups]:
            self.more[host].hide()
            self.more.pop(host).deleteLater()
        for host in groups:
            if host != main and host not in self.more:
                self.more[host] = InPlaceOverlay()
        overlays = {host: self.inplace if host == main else self.more[host] for host in groups}
        for overlay in overlays.values():
            overlay.siblings = tuple(int(o.winId()) for o in overlays.values() if o is not overlay)
        for host, group in groups.items():
            overlay = overlays[host]
            if chosen:
                now = followed_window.area()  # it may have moved since then
                if not now or (now["width"], now["height"]) != (area["width"], area["height"]):
                    overlay.park()
                    continue
                area, frame = now, window_order.frame_of(host)
                if overlay.host == host and overlay.host_frame and frame != overlay.host_frame:
                    self._window_changed(host, True)
            else:
                at = next((b.host_rect for b in group if b.host_rect), None)
                frame = at and (at[0] + area["left"], at[1] + area["top"], at[2] + area["left"], at[3] + area["top"])
            overlay.show_blocks(area, group, host, frame)
            if self._put_down.isActive() and overlay.follows_move or not chosen and host and window_order.frame_of(host) != frame:
                overlay.park()
        if not self._order_timer.isActive():
            self._order_timer.start(ORDER_EVERY)

    def _window_changed(self, window, moved):
        """Windows says so. Right away, because every picture counts."""
        for overlay in self._overlays():
            if not overlay.isVisible() or not overlay.host:
                continue
            if window == overlay.host and window_order.frame_of(window) != overlay.host_frame:
                overlay.follows_move = True
                overlay.park()  # it moves, or it was closed or minimized. What Moji draws would always be a little behind
                self._put_down.start()
            elif not overlay.parked and not moved and not overlay.put_in_order():
                self._try_soon()

    def _try_soon(self):
        """Windows is just putting its windows in another order. The translations shouldn't be away for longer than that takes."""
        self._soon = SOON_TRIES
        self._order_timer.start(SOON_EVERY)

    def _check_order(self):
        for host in {o.host for o in self._overlays() if o.isVisible() and o.host}:
            self._window_changed(host, True)
        for overlay in self._overlays():
            if overlay.isVisible() and not overlay.parked and not overlay.put_in_order():
                self._try_soon()
        if not self._put_down.isActive():  # Windows may have been too busy with its windows to put it in its place
            self._windows_stand_still()
        if self._soon:
            self._soon = self._soon - 1 if any(o.isVisible() and (o.parked or o.behind_since) for o in self._overlays()) else 0
            if not self._soon:
                self._order_timer.start(ORDER_EVERY)

    def _windows_stand_still(self):
        """The translations of a window that was moved, or that could not be put in their place, come back."""
        for overlay in self._overlays():
            overlay.follows_move = False
            if not overlay.isVisible() or not overlay.parked:
                continue
            frame = window_order.frame_of(overlay.host)
            if config.translate_area == "window" and overlay.host == followed_window.id:
                area = followed_window.area()
                if not area or not frame or (area["width"], area["height"]) != (overlay.area["width"], overlay.area["height"]):
                    continue  # the text may be arranged differently now, so it has to be read again
                overlay.host_frame = frame
                overlay.move_to(area)
                overlay.unpark()
            elif frame and frame == overlay.host_frame:
                overlay.unpark()  # back where it was. Otherwise the worker finds out where its texts are now

    def toggle(self):
        if self._hotkey_ready():
            self.set_translating(not config.translate_enabled)

    def set_translating(self, on: bool):
        if self._asking or on == config.translate_enabled:
            return
        if on and config.translate_area == "region" and not config.translate_region:
            if not self.select_region():
                return
        config.translate_enabled = on
        config.save()
        if self._after_change():
            self.show_mode()
        logger.info(f"Translate mode {'ON (hover lookups paused)' if config.translate_enabled else 'OFF'}")

    def mode_name(self) -> str:
        if not config.translate_enabled:
            return "Lookup"
        if config.translate_area == "region":
            return "Translating Region"
        if config.translate_area == "window":
            if followed_window.waits_for_game:
                return "Waiting for your game. Start it, or click Window on the bar to choose it"
            return f"Translating {followed_window.name}" if followed_window.name else "Translating a Window"
        return f"Translating Screen {config.translate_area}"

    def show_mode(self):
        self.mode_label.flash(self.mode_name())

    def show_status(self, text: str, stays: bool):
        """What the OCR engine is doing, such as downloading. Empty text means nothing to report."""
        self.mode_label.set_status(text, stays)

    def cycle_mode(self):
        """Lookup → Translate a dragged area → Translate the whole screen → Lookup."""
        if self._asking or not self._hotkey_ready():
            return
        if not config.translate_enabled:
            if not config.translate_region and not self.select_region():
                return
            config.translate_area = "region"
            config.translate_enabled = True
        elif config.translate_area == "region":
            config.translate_area = str(screen_number_at(QCursor.pos()))  # the screen your mouse is on
        else:
            config.translate_enabled = False
        config.save()
        if self._after_change():
            self.show_mode()
        logger.info(f"Mode: {self.mode_name()}")

    def set_area(self, area: str):
        """'region' or a screen number as a string."""
        if area == "region" and not self.select_region():
            return
        config.translate_area = area
        config.save()
        self._after_change()

    def set_window(self, window):
        """Translate only this window from now on."""
        followed_window.choose(window)
        config.translate_area = "window"
        config.save()
        if self._after_change() and config.translate_enabled:
            self.show_mode()
        logger.info("Translate one window")

    def select_region(self) -> bool:
        from meikipop.gui.region_selector import RegionSelector
        self.hide_all()
        rect = RegionSelector.get_region()
        if not rect:
            return False
        config.translate_region = f"{rect.x()},{rect.y()},{rect.width()},{rect.height()}"
        config.translate_area = "region"
        config.save()
        logger.info(f"Translate region set to {config.translate_region}")
        self._after_change()
        return True

    def _check_offline(self) -> bool:
        """The offline translator is a big download, so ask first, and only once. Without it
        translation stays off. Returns False in that case, after telling the user."""
        if self._asking or not config.translate_enabled or self.worker.effective_engine() != Offline.NAME \
                or config.offline_download == "yes" or not offline_translator.needs_download():
            return True
        usable = offline_translator.usable_level()  # another level that is already downloaded
        if usable and config.offline_download == "no":
            return True
        model = MODELS[offline_translator.level()]
        config.translate_enabled = False  # nothing should start while the question is open
        agreed = False
        if config.offline_download == "ask":
            self._asking = True
            try:
                agreed = dialogs.ask(
                    f"Download the offline translator ({model.title})?",
                    "This is an AI model that lets Moji translate directly on this PC.\n\n"
                    f"•  It's about {readable_size(model.size)} and downloads once.\n"
                    f"•  It uses about {model.memory} of graphics memory while translating.\n"
                    "•  After that it works without internet, and your text is never sent online.\n\n"
                    "You can choose another quality, or download it later, in Settings > Translate.",
                    "Download", "Not now")
            finally:
                self._asking = False
        if agreed:
            config.translate_enabled = True
            self.download_offline()  # also saves the settings
        elif usable:
            config.offline_quality = usable  # keep translating with the one that is here
            config.translate_enabled = agreed = True
            config.save()
        else:
            config.offline_download = "no"
            config.save()
            self.mode_label.flash("Translation is off: the offline translator isn't downloaded. "
                                  "Get it in Settings > Translate.", 8000)
        self.state_changed.emit()
        return agreed

    def offer_lighter(self):
        """The game and the translator fight for the graphics card. Nothing is changed without a yes."""
        now = offline_translator.usable_level()
        if self._asking or not config.translate_enabled:
            return
        if now not in ("best", "balanced"):
            self.mode_label.flash("Translations are slow because the graphics card is busy. Lower graphics settings in the game help.", 10000)
            return
        lighter = MODELS["lightweight"]
        here = offline_translator.installed("lightweight")
        self._asking = True
        try:
            agreed = dialogs.ask(
                "Translations are slow right now",
                "The graphics card is busy, probably with your game.\n\n"
                f"{lighter.title} is a smaller AI model that is much faster and leaves more room for the game. "
                "It makes a few more mistakes.\n\n"
                + ("" if here else f"It's about {readable_size(lighter.size)} and downloads once.\n\n")
                + "You can change this at any time in Settings > Translate.",
                f"Use {lighter.title}" if here else "Download and Use", f"Keep {MODELS[now].title}", take_focus=False)
        finally:
            self._asking = False
        if agreed:
            self.download_offline("lightweight")  # also saves the choice, and downloads only what is missing
            self._after_change()

    def offer_online(self):
        """Next to a game, a new page takes a second or two on this PC, and a quarter of one at Microsoft. It is offered once."""
        if self._asking or not config.translate_enabled or config.preset != "Game" or config.online_offer_seen or \
                self.worker.effective_engine() != Offline.NAME:
            return
        config.online_offer_seen = True
        config.save()
        self._asking = True
        try:
            agreed = dialogs.ask(
                "Translate your game faster?",
                "Your game needs the graphics card too, so a new page takes a moment to translate.\n\n"
                "Microsoft Translator does it online, usually in less than half a second. It's free and needs no account. "
                "The text of your game is then sent to Microsoft, but no pictures. Now it all stays on this PC.\n\n"
                "You can change this at any time in Settings > Translate.",
                "Use Microsoft", "Stay Offline", take_focus=False)
        finally:
            self._asking = False
        if agreed:
            config.translate_engine = MicrosoftFree.NAME
            config.save()
            self._after_change()

    def download_offline(self, level=None):
        """The user agreed. Progress shows in the corner, also when there is no text to translate."""
        offline_translator.download(level)
        self._progress_timer.start()

    def stop_offline_translation(self):
        """The offline translator's files are about to be removed."""
        self._progress_timer.stop()
        self.mode_label.set_status("", False)
        if config.translate_enabled and self.worker.effective_engine() == Offline.NAME:
            config.translate_enabled = False
            self._after_change()

    def offer_to_delete_old_model(self):
        """After a switch to another model, the old one only takes up space. Each one is asked about once."""
        level = offline_translator.level()
        if self._asking or level == self._used_level or not offline_translator.installed(level):
            return
        self._used_level = level
        keep = [k for k in config.offline_keep.split(",") if k and k != level]  # used again: ask again after the next switch
        files = moji_files()
        old = [d for d in files.list() if d.key.startswith("offline_") and (name := d.key.removeprefix("offline_")) in MODELS
               and name != level and name not in keep and offline_translator.installed(name)]
        if not old:
            return
        names = " and ".join(MODELS[d.key.removeprefix("offline_")].title for d in old)
        free = readable_size(sum(d.size for d in old))
        self._asking = True
        try:
            agreed = dialogs.ask(
                f"Delete the old translation model ({names})?",
                f"Moji now translates with {MODELS[level].title}. {names} is still on this PC and takes up {free}.\n\n"
                "If you need it again later, you can download it in Settings > Translate.",
                f"Delete and Free {free}", "Keep It", take_focus=False)
        finally:
            self._asking = False
        if not agreed:
            config.offline_keep = ",".join(dict.fromkeys(keep + [d.key.removeprefix("offline_") for d in old]))
            config.save()
            return
        offline_translator.block()
        removed = False
        try:
            for download in old:
                files.remove(download.key)
            removed = True
            self.mode_label.flash(f"{names} was deleted. That freed {free}.", 6000)
        except InUse as e:
            logger.warning(f"The old model is in use: {e}")
            self.mode_label.flash("The old model is still in use. You can delete it in Settings > Downloads.", 8000)
        finally:
            offline_translator.unblock(removed)

    def _show_download_progress(self):
        state, message = offline_translator.state()
        if state == "busy":
            self.mode_label.set_status(message, True)
            return
        self._progress_timer.stop()
        self.mode_label.set_status("The offline translator is ready." if state == "ready" else message, False)
        self.offer_to_delete_old_model()

    def _after_change(self) -> bool:
        """Returns False when translation could not be turned on (the user has been told why)."""
        allowed = self._check_offline()
        self.worker.reset()
        self.hide_all()
        if not config.translate_enabled and self.shared_state:
            # wake hover lookups back up
            self.shared_state.screenshot_trigger_event.set()
        self.state_changed.emit()
        QTimer.singleShot(0, self.offer_to_delete_old_model)  # not in the middle of what is going on
        return allowed

    def pause_changed(self):
        """Nobody follows the text while Moji is paused, so no translation may stay. Afterwards it starts afresh."""
        self.worker.reset()
        if not config.is_enabled:
            self.hide_all()

    def settings_replaced(self):
        """A preset was chosen."""
        if not self._after_change():
            return
        if config.preset == "Game" and config.translate_area == "window" and not followed_window.waits_for_game:
            self.tell_game()
        else:
            self.show_mode()

    def tell_game(self):
        """Moji only guessed which window is the game."""
        self.mode_label.flash(f"Translating {followed_window.name}. Not your game? Click Window on the bar.", 8000)

    def language_changed(self):
        """Translate what is on the screen again, in the new language."""
        self._after_change()

    def reapply_settings(self):
        self.box.apply_style()
        self.mode_label.settle()
        self.register_hotkeys()
        self._after_change()

    def _hotkey_pressed(self, combo, signal):
        """Windows repeats a held key, so react only once until a key is released. The library's own
        trigger_on_release option can't be used: with it, combinations like ctrl+alt+t never fire."""
        if combo not in self._held_hotkeys:
            self._held_hotkeys.add(combo)
            signal.emit()

    def register_hotkeys(self):
        """Global hotkeys (Windows only for now; uses the same 'keyboard' library as the main hotkey)."""
        try:
            import keyboard
        except ImportError:
            return
        for handle in self._hotkey_handles:
            try:
                keyboard.remove_hotkey(handle)
            except (KeyError, ValueError):
                pass
        self._hotkey_handles = []
        if self._release_hook is None:
            self._release_hook = keyboard.on_release(lambda event: self._held_hotkeys.clear())
        for combo, signal in ((config.translate_toggle_hotkey, self.toggle_requested),
                              (config.translate_region_hotkey, self.region_requested),
                              (config.mode_cycle_hotkey, self.cycle_requested),
                              (config.control_bar_hotkey, self.bar_requested)):
            if combo.strip():
                try:
                    self._hotkey_handles.append(keyboard.add_hotkey(combo, self._hotkey_pressed, args=(combo, signal)))
                    logger.info(f"Translate hotkey registered: {combo}")
                except Exception as e:
                    logger.error(f"Could not register hotkey '{combo}': {e}")
