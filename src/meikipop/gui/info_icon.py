# meikipop/gui/info_icon.py
"""The small "i" next to a setting, and the bubble with its explanation.

Hovering shows the bubble for as long as the mouse is there. A click, Space or Enter keeps it open until the user
clicks somewhere else or presses Esc.
"""
from PyQt6.QtCore import Qt, QEvent, QObject, QPoint, QRect, QTimer
from PyQt6.QtWidgets import QApplication, QFrame, QLabel, QToolButton, QVBoxLayout, QWidget

HOVER_DELAY = 300   # milliseconds
TEXT_WIDTH = 340
GAP = 6


class InfoBubble(QWidget):
    """There is one for each window. It is a window of its own, so the edge of Settings can't cut it off."""

    def __init__(self, window):
        super().__init__(window, Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.icon = None
        self.pinned = False
        frame = QFrame()
        frame.setObjectName("infoBubble")
        self.title, self.text = QLabel(), QLabel()
        self.title.setObjectName("infoTitle")
        for label in (self.title, self.text):
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
        inner = QVBoxLayout(frame)
        inner.setContentsMargins(14, 11, 14, 12)
        inner.setSpacing(5)
        inner.addWidget(self.title)
        inner.addWidget(self.text)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(frame)
        self.timer = QTimer(self)  # stay next to the icon when the page scrolls or the window moves
        self.timer.setInterval(30)
        self.timer.timeout.connect(self._follow)

    def open(self, icon, pinned):
        self.icon, self.pinned = icon, pinned
        self.title.setText(icon.title)
        self.text.setText(icon.text_shown)
        for label in (self.title, self.text):
            label.ensurePolished()
            label.setFixedSize(TEXT_WIDTH, label.heightForWidth(TEXT_WIDTH))
        self.layout().activate()
        self.resize(self.sizeHint())
        self._place()
        self.show()
        self.raise_()
        self.timer.start()
        QApplication.instance().removeEventFilter(self)  # never twice
        QApplication.instance().installEventFilter(self)

    def dismiss(self):
        self.timer.stop()
        QApplication.instance().removeEventFilter(self)
        self.icon, self.pinned = None, False
        self.hide()

    def _place(self):
        corner = self.icon.mapToGlobal(QPoint(0, 0))
        space = (QApplication.screenAt(corner) or QApplication.primaryScreen()).availableGeometry()
        y = corner.y() + self.icon.height() + GAP
        if y + self.height() > space.bottom():
            y = corner.y() - GAP - self.height()
        x = min(corner.x() - 12, space.right() - self.width())
        self.move(max(x, space.left()), max(y, space.top()))

    def _follow(self):
        if self.icon.visibleRegion().isEmpty():  # scrolled away, or the window was closed
            self.dismiss()
        else:
            self._place()

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind == QEvent.Type.MouseButtonPress:
            at = event.globalPosition().toPoint()
            on_icon = QRect(self.icon.mapToGlobal(QPoint(0, 0)), self.icon.size()).contains(at)
            if not on_icon and not self.geometry().contains(at):
                self.dismiss()  # and the click still does what it normally does
        elif kind in (QEvent.Type.KeyPress, QEvent.Type.ShortcutOverride) and event.key() == Qt.Key.Key_Escape:
            if kind == QEvent.Type.KeyPress:
                self.dismiss()
                return True  # close the bubble, not Settings
            event.accept()
        elif kind == QEvent.Type.WindowDeactivate and watched is self.parentWidget():
            self.dismiss()  # a click in another program
        return False


class InfoIcon(QToolButton):
    def __init__(self, title, text, parent=None):
        super().__init__(parent)
        self.title, self.text_shown = title, text
        self.setObjectName("info")
        self.setText("i")
        self.setFixedSize(18, 18)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setAccessibleName(f"About {title}")
        self.setAccessibleDescription(text)
        self.clicked.connect(lambda: self._bubble().open(self, True))
        self.hover = QTimer(self)
        self.hover.setSingleShot(True)
        self.hover.setInterval(HOVER_DELAY)
        self.hover.timeout.connect(self._peek)

    def _bubble(self):
        window = self.window()
        return window.findChild(InfoBubble, options=Qt.FindChildOption.FindDirectChildrenOnly) or InfoBubble(window)

    def _peek(self):
        if not self._bubble().pinned:
            self._bubble().open(self, False)

    def enterEvent(self, event):
        self.hover.start()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.hover.stop()
        bubble = self._bubble()
        if bubble.icon is self and not bubble.pinned:
            bubble.dismiss()
        super().leaveEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.click()  # otherwise Enter would press Save
        else:
            super().keyPressEvent(event)

    def event(self, event):
        if event.type() == QEvent.Type.ToolTip:
            return True  # the bubble does this
        return super().event(event)


class LabelIcon(QObject):
    """Keeps an icon just after a label's text. It isn't inside the label, because a grayed out label would
    also turn off its icon, and that is when an explanation helps the most."""
    WHEN = (QEvent.Type.Resize, QEvent.Type.Move, QEvent.Type.Show, QEvent.Type.ShowToParent,
            QEvent.Type.HideToParent, QEvent.Type.FontChange, QEvent.Type.StyleChange)

    def __init__(self, label, title, text):
        super().__init__(label)
        self.label = label
        self.icon = InfoIcon(title, text, label.parentWidget())
        label.installEventFilter(self)
        self.update()

    def update(self):
        label, icon = self.label, self.icon
        icon.setVisible(not label.isHidden())
        icon.move(label.x() + label.fontMetrics().horizontalAdvance(label.text()) + 6,
                  label.y() + max((label.height() - icon.height()) // 2, 0))
        icon.raise_()

    def eventFilter(self, label, event):
        if event.type() in self.WHEN:
            self.update()
        return False
