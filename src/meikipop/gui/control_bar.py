# meikipop/gui/control_bar.py
"""The bar on the screen: mode, area, languages and Settings, without the tray menu.

It never takes the keyboard away from a game or video, and it is left out of screenshots, so Moji can still
read what is behind it. It can be dragged anywhere (see bar_place.py). Hidden, only a small tab stays at the
nearest edge. Turned off in Settings, nothing does."""
import logging
import math
import sys
import time

from PyQt6.QtCore import QEvent, QObject, QPoint, QPointF, QPropertyAnimation, QRect, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QCursor, QFont, QFontMetrics, QGuiApplication, QIcon, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import (QAbstractButton, QApplication, QButtonGroup, QFrame, QHBoxLayout, QLabel, QMenu, QPushButton,
                             QSlider, QToolTip, QWidget, QWidgetAction)

from meikipop.config.config import APP_NAME, config
from meikipop.gui import bar_place, window_list
from meikipop.gui.translate_overlay import hide_from_screen_capture, screen_number_at
from meikipop.gui.ui_theme import menu_stylesheet, resolve_theme
from meikipop.translate.engines import SOURCE_LANGUAGES, TARGET_LANGUAGES
from meikipop.utils import open_windows
from meikipop.utils.followed_window import followed_window
from meikipop.utils.paths import paths

logger = logging.getLogger(__name__)

SHADOW = 10      # space around the bar for its shadow
BAR_HEIGHT = 40
TAB_SIZE = QSize(57, 17)   # at the top edge
FADE = 160       # milliseconds until it is fully visible under the mouse
OUTWARDS = {"top": "up", "bottom": "down", "left": "left", "right": "right"}  # the arrow on the button that hides the bar
INWARDS = {"top": "down", "bottom": "up", "left": "right", "right": "left"}   # the arrow on the tab
PAUSED, ON_PAUSED = "#F5B83D", "#2A1E00"  # stands out in every theme
FONT = '"Segoe UI Variable Text", "Segoe UI", "Noto Sans", sans-serif'


def _keep_out_of_sight(widget):
    """Moji reads and translates what is behind this window, as if it weren't there."""
    if QGuiApplication.platformName() == "windows":
        hide_from_screen_capture(widget)
        open_windows.see_through.add(int(widget.winId()))


def _mix(color, other, amount):
    a, b = QColor(color), QColor(other)
    return QColor(*(round(x + (y - x) * amount) for x, y in zip(a.getRgb()[:3], b.getRgb()[:3])))


def _draw_symbol(painter, kind, center, color):
    """The icons are drawn instead of loaded, so they are sharp at any size and match every theme."""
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
            path.moveTo(center + QPointF(*line[0]))
            for point in line[1:]:
                path.lineTo(center + QPointF(*point))
    painter.drawPath(path)


class _Symbol(QAbstractButton):
    """A button that is only an icon."""

    def __init__(self, kind, name, size):
        super().__init__()
        self.kind, self.color, self.hover = kind, "#888888", None
        self.setFixedSize(size)
        self.setAccessibleName(name)
        self.setToolTip(name)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.hover and self.underMouse():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(self.hover))
            painter.drawRoundedRect(QRectF(self.rect()), 7, 7)
        _draw_symbol(painter, self.kind, QRectF(self.rect()).center(), self.color)
        painter.end()

    def enterEvent(self, event):
        self.update()

    def leaveEvent(self, event):
        self.update()


class _Language(QPushButton):
    """The chosen language with a small arrow. Clicking it opens the list."""

    def __init__(self, name):
        super().__init__()
        self.setObjectName("language")
        self.setAccessibleName(name)
        self.arrow_color = "#888888"

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        _draw_symbol(painter, "small down", QPointF(self.width() - 12, self.height() / 2 + 0.5), self.arrow_color)
        painter.end()


class _Pause(QPushButton):
    """Says "Pause" while Moji works, and is a bright "Paused" while it doesn't."""

    def __init__(self):
        super().__init__()
        self.setObjectName("pause")
        self.setCheckable(True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.symbol_color = "#888888"

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        _draw_symbol(painter, "play" if self.isChecked() else "pause", QPointF(15, self.height() / 2),
                     self.symbol_color)
        painter.end()


class _TopWindow(QWidget):
    """A small window in front of everything that never becomes the active one."""
    left = pyqtSignal()  # the mouse went away

    def __init__(self):
        super().__init__()
        self.mouse_is_over = False
        self._fade = QPropertyAnimation(self, b"windowOpacity", self)
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint |
                            Qt.WindowType.Tool | Qt.WindowType.WindowDoesNotAcceptFocus |
                            Qt.WindowType.NoDropShadowWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_AlwaysShowToolTips)  # also while another program is in use
        self.setProperty("hideWhileDrawing", True)  # see RegionSelector.get_region
        self.setWindowTitle(APP_NAME)
        self.theme = resolve_theme(config.app_theme)

    def showEvent(self, event):
        super().showEvent(event)
        _keep_out_of_sight(self)

    def hideEvent(self, event):
        super().hideEvent(event)
        self.mouse_is_over = False

    def enterEvent(self, event):
        self.mouse_is_over = True
        self.set_opacity(1.0, fade=True)

    def leaveEvent(self, event):
        self.mouse_is_over = False
        self.left.emit()

    def set_opacity(self, opacity: float, fade: bool):
        running = self._fade.state() == QPropertyAnimation.State.Running
        if abs((self._fade.endValue() if running else self.windowOpacity()) - opacity) < 0.005:
            return
        self._fade.stop()
        if not fade or not self.isVisible():
            self.setWindowOpacity(opacity)
            return
        self._fade.setDuration(FADE)
        self._fade.setStartValue(self.windowOpacity())
        self._fade.setEndValue(opacity)
        self._fade.start()


class _Bar(_TopWindow):
    dragged = pyqtSignal(QPoint, QPoint)  # where its corner would be, and where the mouse is
    dropped = pyqtSignal()
    put_back = pyqtSignal()

    def __init__(self):
        super().__init__()
        self._grabbed = None  # (mouse, window) when the mouse button went down
        self.is_dragged = False
        row = QHBoxLayout(self)
        row.setContentsMargins(SHADOW + 14, SHADOW, SHADOW + 8, SHADOW)
        row.setSpacing(10)
        row.setSizeConstraint(QHBoxLayout.SizeConstraint.SetFixedSize)  # as wide as its content
        logo = self.logo = QLabel()
        logo.setPixmap(QIcon(paths.get_resource_path("icon.ico")).pixmap(QSize(16, 16), self.devicePixelRatioF()))
        logo.setFixedHeight(BAR_HEIGHT)
        logo.setCursor(Qt.CursorShape.SizeAllCursor)
        logo.setToolTip("Drag to move this bar. Double-click to put it back at the top.")
        row.addWidget(logo)
        row.addSpacing(4)

        self.lookup, self.translate = self._pair(row, "Lookup", "Translate")
        self.lookup.setToolTip("Point at a Japanese word to see its meaning")
        self.translate.setToolTip("Translate the text on your screen")
        self.full_screen, self.window_button, self.region = self._pair(row, "Full Screen", "Window", "Region")
        self.window_button.setVisible(sys.platform == "win32")
        self.full_screen.setToolTip("Read the whole screen")
        self.region.setToolTip("Draw a box, and Moji reads only what is inside. Click again to draw a new one.")

        row.addWidget(self._divider())
        self.source = _Language("Source Language")
        self.arrow = _Symbol("arrow", "", QSize(16, 28))
        self.arrow.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.target = _Language("Target Language")
        languages = QHBoxLayout()
        languages.setSpacing(3)
        for widget in (self.source, self.arrow, self.target):
            languages.addWidget(widget)
        row.addLayout(languages)
        row.addWidget(self._divider())

        self.pause = _Pause()
        self.opacity = _Symbol("opacity", "Make this bar see-through", QSize(28, 28))
        self.settings = _Symbol("gear", "Settings", QSize(28, 28))
        self.hide_button = _Symbol("up", "Hide this bar", QSize(28, 28))
        icons = QHBoxLayout()
        icons.setSpacing(2)
        icons.addWidget(self.pause)
        icons.addWidget(self.opacity)
        icons.addWidget(self.settings)
        icons.addWidget(self.hide_button)
        row.addLayout(icons)
        for widget in (self, *self.findChildren(QWidget)):
            widget.installEventFilter(self)

    def eventFilter(self, widget, event):
        """The bar can be grabbed anywhere, also at a button. Only without moving it is a click."""
        kind = event.type()
        if kind == QEvent.Type.MouseButtonDblClick and widget is self.logo:
            self.put_back.emit()
            return True
        if kind == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            self._grabbed = event.globalPosition().toPoint(), self.pos()
        elif kind == QEvent.Type.MouseMove and self._grabbed and event.buttons() & Qt.MouseButton.LeftButton:
            mouse, window = self._grabbed
            moved = event.globalPosition().toPoint() - mouse
            if not self.is_dragged and moved.manhattanLength() >= QApplication.startDragDistance():
                self.is_dragged = True
                QToolTip.hideText()
                if isinstance(widget, QAbstractButton):
                    widget.setDown(False)
            if self.is_dragged:
                self.dragged.emit(window + moved, event.globalPosition().toPoint())
                return True
        elif kind == QEvent.Type.MouseButtonRelease and self._grabbed:
            self._grabbed = None
            if self.is_dragged:
                self.is_dragged = False
                self.dropped.emit()
                return True
        return super().eventFilter(widget, event)

    def _pair(self, row, *names):
        """Choices next to each other, one of them chosen."""
        track = QFrame()
        track.setObjectName("track")
        track.setFixedHeight(28)
        inside = QHBoxLayout(track)
        inside.setContentsMargins(3, 3, 3, 3)
        inside.setSpacing(0)
        group = QButtonGroup(track)
        buttons = []
        for name in names:
            button = QPushButton(name)
            button.setObjectName("choice")
            button.setCheckable(True)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            group.addButton(button)
            inside.addWidget(button)
            buttons.append(button)
        row.addWidget(track)
        return buttons

    @staticmethod
    def _divider():
        line = QFrame()
        line.setObjectName("divider")
        line.setFixedSize(1, 18)
        return line

    def apply_theme(self):
        t = self.theme = resolve_theme(config.app_theme)
        dim = _mix(t["muted"], t["surface"], 0.3).name()
        chosen, on_chosen = t["accent"], t["on_accent"]
        if not config.is_enabled:  # nothing is active, so nothing lights up except "Paused"
            chosen, on_chosen = _mix(t["muted"], t["surface"], 0.7).name(), t["text"]
        self.setStyleSheet(f"""
            QWidget {{ font-family: {FONT}; font-size: 13px; }}
            QFrame#track {{ background: {t['bg'] if t['bg'] != '#000000' else t['field']}; border-radius: 9px; }}
            QFrame#divider {{ background: {t['border']}; }}
            QPushButton#choice {{ color: {t['muted']}; background: transparent; border: none; border-radius: 7px;
                                  padding: 0; min-height: 22px; max-height: 22px; }}
            QPushButton#choice:hover {{ color: {t['text']}; }}
            QPushButton#choice:checked {{ background: {chosen}; color: {on_chosen};
                                          font-weight: 600; }}
            QPushButton#language {{ color: {t['text']}; background: transparent; border: none; border-radius: 7px;
                                    padding: 0 22px 0 8px; min-height: 28px; max-height: 28px; }}
            QPushButton#language:hover {{ background: {t['hover']}; }}
            QPushButton#language:disabled {{ color: {dim}; background: transparent; }}
            QPushButton#pause {{ color: {t['muted']}; background: transparent; border: none; border-radius: 7px;
                                 padding: 0 0 0 26px; min-height: 28px; max-height: 28px; text-align: left; }}
            QPushButton#pause:hover {{ background: {t['hover']}; }}
            QPushButton#pause:checked {{ background: {PAUSED}; color: {ON_PAUSED}; font-weight: 600; }}
            QToolTip {{ background: {t['surface']}; color: {t['text']}; border: 1px solid {t['border']};
                        padding: 5px 8px; }}""")
        for symbol in (self.opacity, self.settings, self.hide_button):
            symbol.color, symbol.hover = t["muted"], t["hover"]
        for button in (self.lookup, self.translate, self.full_screen, self.window_button, self.region):
            button.setFixedWidth(self._bold_width(button, button.text()) + 26)
        self.pause.setFixedWidth(self._bold_width(self.pause, "Paused") + 38)
        self.pause.symbol_color = t["muted"] if config.is_enabled else ON_PAUSED
        translating = config.translate_enabled
        for symbol in (self.source, self.target):
            symbol.arrow_color = t["muted"] if translating else dim
        self.arrow.color = t["muted"] if translating else dim
        self.update()

    @staticmethod
    def _bold_width(button, text) -> int:
        """Room for the bold text, so nothing moves when it is chosen."""
        button.ensurePolished()
        font = QFont(button.font())
        font.setWeight(QFont.Weight.DemiBold)
        return QFontMetrics(font).horizontalAdvance(text)

    def body(self) -> QRectF:
        return QRectF(self.rect()).adjusted(SHADOW, SHADOW, -SHADOW, -SHADOW)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        body = self.body()
        for i in range(SHADOW - 2, 0, -1):  # a soft shadow: see-through layers on top of each other
            painter.setBrush(QColor(0, 0, 0, 7))
            painter.drawRoundedRect(body.adjusted(-i, 2 - i, i, 2 + i), 13 + i, 13 + i)
        painter.setPen(QPen(QColor(self.theme["border"]), 1))
        painter.setBrush(QColor(self.theme["surface"]))
        painter.drawRoundedRect(body.adjusted(0.5, 0.5, -0.5, -0.5), 13, 13)
        painter.end()


class _Tab(_TopWindow):
    """What stays of the bar while it is hidden."""

    def __init__(self):
        super().__init__()
        self.edge = "top"
        self.setFixedSize(TAB_SIZE)
        self.button = _Symbol("down", "Show the Moji bar", TAB_SIZE)
        self.button.setParent(self)

    def set_edge(self, edge, size):
        self.edge, self.button.kind = edge, INWARDS[edge]
        self.setFixedSize(size)
        self.button.setFixedSize(size)
        self.update()

    def apply_theme(self):
        t = self.theme = resolve_theme(config.app_theme)
        self.button.color = t["muted"] if config.is_enabled else ON_PAUSED
        self.button.setToolTip("Show the Moji bar" if config.is_enabled else "Moji is paused. Click to show the bar.")
        self.setStyleSheet(f"QToolTip {{ background: {t['surface']}; color: {t['text']}; "
                           f"border: 1px solid {t['border']}; padding: 5px 8px; font-family: {FONT}; }}")
        self.update()

    def body(self) -> QRectF:
        return QRectF(self.rect())

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(self.theme["border"]), 1))
        painter.setBrush(QColor(self.theme["surface"] if config.is_enabled else PAUSED))
        # two of its corners are outside of the screen, so only the others are round
        shape = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        {"top": shape.setTop, "left": shape.setLeft}.get(self.edge, lambda _: None)(-10)
        {"bottom": shape.setBottom, "right": shape.setRight}.get(self.edge, lambda _: None)(max(self.width(), self.height()) + 10)
        painter.drawRoundedRect(shape, 7, 7)
        painter.end()


class ControlBar(QObject):
    """Keeps the bar in step with Moji. The settings are the truth: every click changes them, then refresh()."""

    def __init__(self, controller, screen_manager, tray_icon):
        super().__init__()
        self.controller = controller
        self.screen_manager = screen_manager
        self.tray_icon = tray_icon
        self.bar, self.tab = _Bar(), _Tab()
        self.menu = None
        self._menu_closed = 0.0
        self._outside = QTimer(self)
        self._outside.setInterval(30)
        self._outside.timeout.connect(self._close_menu_after_click_outside)

        bar = self.bar
        bar.lookup.clicked.connect(lambda: self._do(controller.set_translating, False))
        bar.translate.clicked.connect(lambda: self._do(controller.set_translating, True))
        bar.full_screen.clicked.connect(lambda: self._do(self._choose_area, False))
        bar.window_button.clicked.connect(self._open_window_list)
        bar.region.clicked.connect(lambda: self._do(self._choose_area, True))
        bar.source.clicked.connect(lambda: self._open_languages(bar.source, SOURCE_LANGUAGES, "translate_source_lang"))
        bar.target.clicked.connect(lambda: self._open_languages(bar.target, TARGET_LANGUAGES, "translate_target_lang"))
        bar.pause.clicked.connect(lambda: self._do(tray_icon.toggle_enabled_state))
        bar.settings.clicked.connect(lambda: self._do(tray_icon.show_settings))
        bar.opacity.clicked.connect(self._open_opacity)
        bar.hide_button.clicked.connect(self.toggle_hidden)
        self.tab.button.clicked.connect(self.toggle_hidden)
        bar.dragged.connect(self._drag_to)
        bar.dropped.connect(self._remember_place)
        bar.put_back.connect(self._put_back)
        for window in (self.bar, self.tab):
            window.left.connect(self.apply_opacity)
        self._opacity_preview = None  # while the slider in Settings is moved

        controller.state_changed.connect(self.refresh)
        controller.bar_requested.connect(self.toggle_hidden)
        controller.overlay_shown.connect(self._stay_in_front)
        controller.bar_opacity_previewed.connect(self.preview_opacity)
        tray_icon.scan_area_action_group.triggered.connect(self.refresh)  # after the tray's own reaction
        tray_icon.paused_changed.connect(self.refresh)
        app = QGuiApplication.instance()
        QGuiApplication.styleHints().colorSchemeChanged.connect(self.refresh)  # Theme: System
        self._screens = []
        # A little later, because Qt still moves windows around when a monitor comes or goes
        self._screens_changed = QTimer(self)
        self._screens_changed.setSingleShot(True)
        self._screens_changed.timeout.connect(self._watch_screens)
        for change in (app.primaryScreenChanged, app.screenAdded, app.screenRemoved):
            change.connect(lambda *_: self._screens_changed.start(0))
        self._watch_screens()

    # What the buttons do

    def _do(self, action, *args):
        QToolTip.hideText()
        try:
            action(*args)
        finally:
            self.refresh()  # also when nothing came of it, for example if no box was drawn

    def _choose_area(self, region: bool):
        """Lookup and translate each have their own area, like in the tray menu. But as long as nothing was ever chosen
        for translate, Full Screen counts for both: someone new clicks Full Screen, then Translate, and expects that."""
        if not region and config.translate_area == "region" and not config.translate_region and not config.translate_enabled:
            config.translate_area = str(screen_number_at(QCursor.pos()))
            config.save()
        now = config.translate_area if config.translate_enabled else self.screen_manager.scan_area
        if not region and now not in ("region", "window"):
            return  # it reads a whole screen already, maybe another one that was picked in the tray menu
        area = "region" if region else str(screen_number_at(QCursor.pos()))
        if config.translate_enabled:
            self.controller.set_area(area)
        else:
            self.screen_manager.choose_area(area)
            self.tray_icon.update_scan_area_check()

    def _open_languages(self, button, languages, setting):
        if time.monotonic() - self._menu_closed < 0.3:
            return  # this click has just closed the list
        QToolTip.hideText()
        menu = self._new_menu()
        for name, code in languages.items():
            action = menu.addAction(name)
            action.setCheckable(True)
            action.setChecked(code == getattr(config, setting))
            action.triggered.connect(lambda _, code=code: self._set_language(setting, code))
        self._show_menu(menu, button)

    def _open_opacity(self):
        """A small slider. The bar shows it at once, and it is kept when the slider closes, the same as in Settings."""
        if time.monotonic() - self._menu_closed < 0.3:
            return
        QToolTip.hideText()
        menu, t = self._new_menu(), resolve_theme(config.app_theme)
        row = QWidget()
        inside = QHBoxLayout(row)
        inside.setContentsMargins(12, 8, 12, 8)
        slider, label = QSlider(Qt.Orientation.Horizontal), QLabel(f"{config.control_bar_opacity}%")
        slider.setAccessibleName("Bar Opacity")
        slider.setRange(10, 100)
        slider.setValue(config.control_bar_opacity)
        slider.setFixedWidth(130)
        slider.setStyleSheet(f"""QSlider::groove:horizontal {{ height: 4px; border-radius: 2px; background: {t['border']}; }}
            QSlider::sub-page:horizontal {{ border-radius: 2px; background: {t['accent']}; }}
            QSlider::handle:horizontal {{ width: 14px; margin: -5px 0; border-radius: 7px; background: {t['accent']}; }}""")
        label.setFixedWidth(38)
        label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        label.setStyleSheet(f"color: {t['text']}; font-family: {FONT}; font-size: 13px;")
        inside.addWidget(slider)
        inside.addWidget(label)
        action = QWidgetAction(menu)
        action.setDefaultWidget(row)
        menu.addAction(action)
        slider.valueChanged.connect(lambda percent: (label.setText(f"{percent}%"), self.preview_opacity(percent)))
        menu.aboutToHide.connect(lambda: self._keep_opacity(slider.value()))
        self._show_menu(menu, self.bar.opacity)

    def _keep_opacity(self, percent):
        self._opacity_preview = None
        if percent != config.control_bar_opacity:
            config.control_bar_opacity = percent
            config.save()
            self.controller.bar_opacity_changed.emit(percent)

    def _open_window_list(self):
        """Which window? The one in front comes first."""
        self.refresh()  # nothing is chosen yet
        if time.monotonic() - self._menu_closed < 0.3:
            return
        QToolTip.hideText()
        menu = self._new_menu()
        window_list.fill(menu, lambda window: self._do(self._choose_window, window))
        self._show_menu(menu, self.bar.window_button)

    def _choose_window(self, window):
        if config.translate_enabled:
            self.controller.set_window(window)
            return
        if config.translate_area == "region" and not config.translate_region:  # as with Full Screen: it counts for both
            config.translate_area = "window"
        followed_window.choose(window)
        config.save()
        self.screen_manager.choose_area("window")
        self.tray_icon.update_scan_area_check()

    def _new_menu(self):
        menu = self.menu = QMenu(self.bar)
        menu.setStyleSheet(menu_stylesheet(config.app_theme))
        return menu

    def _show_menu(self, menu, button):
        menu.aboutToHide.connect(self._menu_hidden)
        at, height = button.mapToGlobal(QPoint(0, button.height() + 8)), menu.sizeHint().height()
        if at.y() + height > self.bar.screen().availableGeometry().bottom():  # the bar is far down: open it upwards
            at.setY(max(button.mapToGlobal(QPoint(0, -8)).y() - height, self.bar.screen().availableGeometry().top()))
        menu.popup(at)
        _keep_out_of_sight(menu)
        self._mouse_was_pressed()  # forget the click that opened it
        self._outside.start()

    def _menu_hidden(self):
        self._outside.stop()
        self._menu_closed = time.monotonic()
        if self.menu:
            open_windows.see_through.discard(int(self.menu.winId()))
            self.menu.deleteLater()
            self.menu = None
        self.apply_opacity()

    @staticmethod
    def _mouse_was_pressed() -> bool:
        """Whether a mouse button is or was down since the last time, in any program."""
        if sys.platform != "win32":
            return False
        import ctypes
        return any([ctypes.windll.user32.GetAsyncKeyState(button) & 0x8001 for button in (1, 2)])

    def _close_menu_after_click_outside(self):
        """Moji isn't the active program, so Windows doesn't tell it about clicks in other windows."""
        if self._mouse_was_pressed() and self.menu and not self.menu.geometry().contains(QCursor.pos()):
            self.menu.close()

    def _set_language(self, setting, code):
        if getattr(config, setting) != code:
            setattr(config, setting, code)
            config.save()
            self.controller.language_changed()
        self.refresh()

    def toggle_hidden(self):
        if not config.control_bar_enabled:
            return
        QToolTip.hideText()
        if self.menu:
            self.menu.close()
        config.control_bar_hidden = not config.control_bar_hidden
        config.save()
        self.refresh()

    # What it shows

    def refresh(self, *_):
        bar, translating = self.bar, config.translate_enabled
        area = config.translate_area if translating else self.screen_manager.scan_area
        (bar.translate if translating else bar.lookup).setChecked(True)
        {"region": bar.region, "window": bar.window_button}.get(area, bar.full_screen).setChecked(True)
        bar.window_button.setToolTip((f"Reads only this window: {followed_window.name}\nClick to choose another one." if area == "window" and
                                      followed_window.name else "Choose one window. Moji reads only that one, also when you move it."))
        for button, languages, code, name in (
                (bar.source, SOURCE_LANGUAGES, config.translate_source_lang, "Language to translate from"),
                (bar.target, TARGET_LANGUAGES, config.translate_target_lang, "Language to translate into")):
            button.setText(next((n for n, c in languages.items() if c == code), code))
            button.setEnabled(translating)
            button.setToolTip(name if translating else "Only for Translate. Lookup is always Japanese.")
        key = config.peek_key.title()
        bar.translate.setToolTip("Translate the text on your screen" + (f". Hold {key} to see the original." if key else ""))
        bar.pause.setChecked(not config.is_enabled)
        bar.pause.setText("Pause" if config.is_enabled else "Paused")
        bar.pause.setToolTip("Stop reading the screen for now" if config.is_enabled
                             else "Moji is paused. Click to continue.")
        bar.apply_theme()
        self.tab.apply_theme()
        if not config.control_bar_enabled:
            if self.menu:
                self.menu.close()
            bar.hide()
            self.tab.hide()
            self.controller.inplace.keep_clear = QRect()
            return
        shown, other = (self.tab, bar) if config.control_bar_hidden else (bar, self.tab)
        other.hide()
        self._place()
        self.apply_opacity(fade=False)
        shown.show()
        self._place()  # the width is only final once it is visible
        self.controller.inplace.keep_clear = self.area()

    def _place(self):
        if self.bar.is_dragged:
            return
        self.bar.adjustSize()
        size = self.bar.body().toRect().size()
        place = bar_place.from_text(config.control_bar_place)
        # Without its monitor it is where everybody finds it, and goes back when the monitor is there again
        screen = bar_place.find_screen(place, QGuiApplication.screens()) if place else None
        area = (screen or QGuiApplication.primaryScreen()).availableGeometry()  # without the taskbar
        rect = bar_place.rect_at(place, area, size) if screen else bar_place.usual(area, size)
        self.bar.move(rect.topLeft() - QPoint(SHADOW, SHADOW))
        self._set_edge(rect, area)

    def _set_edge(self, rect, area):
        """Hidden, only a tab is left at the nearest edge. The button that hides the bar points there."""
        edge, tab = bar_place.nearest_edge(rect, area), bar_place.tab_rect(rect, area, TAB_SIZE)
        self.tab.set_edge(edge, tab.size())
        self.tab.move(tab.topLeft())
        if self.bar.hide_button.kind != OUTWARDS[edge]:
            self.bar.hide_button.kind = OUTWARDS[edge]
            self.bar.hide_button.update()

    def _drag_to(self, corner: QPoint, mouse: QPoint):
        screens = QGuiApplication.screens()
        # Between two monitors there may be a gap, for example when their scaling differs
        screen = QGuiApplication.screenAt(mouse) or min(screens, key=lambda s: (
            bar_place.kept_inside(QRect(mouse, QSize(1, 1)), s.geometry()).topLeft() - mouse).manhattanLength())
        area, size = screen.availableGeometry(), self.bar.body().toRect().size()
        rect = bar_place.kept_inside(QRect(corner + QPoint(SHADOW, SHADOW), size), area)
        rect = bar_place.kept_inside(bar_place.snapped(rect, area), area)
        self.bar.move(rect.topLeft() - QPoint(SHADOW, SHADOW))
        self._set_edge(rect, area)
        self._dragged_to = bar_place.place_of(rect, screen, area)

    def _remember_place(self):
        config.control_bar_place = bar_place.to_text(self._dragged_to)
        config.save()
        self.controller.inplace.keep_clear = self.area()

    def _put_back(self):
        config.control_bar_place = ""
        config.save()
        self.refresh()

    # How see-through it is

    def apply_opacity(self, fade=True):
        percent = config.control_bar_opacity if self._opacity_preview is None else self._opacity_preview
        resting = min(max(percent, 10), 100) / 100
        for window in (self.bar, self.tab):
            in_use = window is self.bar and (self.menu or window.is_dragged)
            bright = self._opacity_preview is None and (window.mouse_is_over or in_use)
            window.set_opacity(1.0 if bright else resting, fade)

    def preview_opacity(self, percent):
        """While the slider in Settings is moved. None: Settings was closed."""
        self._opacity_preview = percent
        self.apply_opacity(fade=False)

    def area(self) -> QRect:
        """Where the bar or its tab is, without the shadow."""
        window = self.tab if config.control_bar_hidden else self.bar
        return window.body().toRect().translated(window.pos())

    def is_under_mouse(self) -> bool:
        return (self.bar.isVisible() or self.tab.isVisible()) and self.area().contains(QCursor.pos())

    def _stay_in_front(self):
        """New translations come up in front of everything, also of the bar."""
        for window in (self.bar, self.tab, self.menu):
            if window and window.isVisible():
                window.raise_()

    def _watch_screens(self):
        for screen in self._screens:
            try:
                screen.availableGeometryChanged.disconnect(self.refresh)
            except (RuntimeError, TypeError):
                pass  # that screen was unplugged
        self._screens = QGuiApplication.screens()
        for screen in self._screens:
            screen.availableGeometryChanged.connect(self.refresh)
        if self._screens:
            self.refresh()
