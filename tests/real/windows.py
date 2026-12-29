"""Windows like the ones people open over a game: a browser with an English page. Also a plain background, so that nothing of the
user's is recorded. Runs as a program of its own, as other programs do.

Orders come as lines of JSON: {"do": "open", "name": "browser", "rect": [x, y, width, height]} and so on, see `Desk`. All places
are in pixels of the screen. Every move is written down with its time."""
import ctypes
import json
import os
import sys
import threading
import time
from ctypes import wintypes

from PyQt6.QtCore import QObject, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QImage, QPainter
from PyQt6.QtWidgets import QApplication, QWidget

from meikipop.screenshot.window_capture import Capture
from tests.real.game import to_front

user = ctypes.WinDLL("user32")
user.SetWindowPos.argtypes = [ctypes.c_void_p, ctypes.c_void_p] + [ctypes.c_int] * 4 + [ctypes.c_uint]
user.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
user.GetClientRect.argtypes = user.ClientToScreen.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
STORY = ("The quick brown fox jumps over the lazy dog near the river bank. A calm evening settles over the small town while people "
         "walk home from work. The market closes at eight and the last bus leaves soon after. Nobody noticed the letter on the "
         "table until the next morning. It said that the bridge would stay closed for another week. ") * 6


class Page(QWidget):
    """An ordinary window. Its content never changes, so anything else that shows up on it was put there by someone else."""

    def __init__(self, title, plain):
        super().__init__()
        self.plain = plain
        self.setWindowTitle(title)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        flags = Qt.WindowType.Window | Qt.WindowType.WindowDoesNotAcceptFocus
        self.setWindowFlags(flags | Qt.WindowType.FramelessWindowHint if plain else flags)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#101418" if self.plain else "#F4F6FA"))
        if not self.plain:
            painter.fillRect(0, 0, self.width(), 40, QColor("#D5DCE8"))
            font = QFont("Segoe UI")
            font.setPixelSize(18)
            font.setStyleStrategy(QFont.StyleStrategy.NoSubpixelAntialias)  # or its letters change color a little when it is covered
            painter.setFont(font)
            painter.setPen(QColor("#303030"))
            painter.drawText(self.rect().adjusted(24, 60, -24, -10), int(Qt.TextFlag.TextWordWrap), STORY)
        painter.end()


class Desk(QObject):
    ordered = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.windows, self.drags = {}, {}
        self.ordered.connect(self.obey)
        self.timer = QTimer(self, timerType=Qt.TimerType.PreciseTimer, interval=4)
        self.timer.timeout.connect(self.drag)
        threading.Thread(target=self.listen, daemon=True).start()

    def listen(self):
        for line in sys.stdin:
            self.ordered.emit(line)
        self.ordered.emit('{"do": "end"}')

    def tell(self, name, what):
        window, rect, corner = self.windows.get(name), wintypes.RECT(), wintypes.POINT()
        if window is not None:
            handle = int(window.winId())
            user.GetClientRect(handle, ctypes.byref(rect))
            user.ClientToScreen(handle, ctypes.byref(corner))
        print(json.dumps(dict(t=time.perf_counter(), name=name, what=what, id=int(window.winId()) if window is not None else 0,
                              inside=[corner.x, corner.y, corner.x + rect.right, corner.y + rect.bottom])), flush=True)

    @staticmethod
    def save_look(handle, path):
        """A picture of the window by itself, whatever lies over it."""
        inside, corner, frame = wintypes.RECT(), wintypes.POINT(), wintypes.RECT()
        user.GetClientRect(handle, ctypes.byref(inside))
        user.ClientToScreen(handle, ctypes.byref(corner))
        ctypes.WinDLL("dwmapi").DwmGetWindowAttribute(ctypes.c_void_p(handle), 9, ctypes.byref(frame), 16)
        x, y = corner.x - frame.left, corner.y - frame.top
        capture = Capture(window=handle)
        shot = capture.first((x, y, x + inside.right, y + inside.bottom))
        capture.close()
        QImage(shot.raw, shot.width, shot.height, shot.width * 4, QImage.Format.Format_RGB32).save(path)

    def place(self, name, x, y, width=0, height=0, front=True):
        user.SetWindowPos(int(self.windows[name].winId()), 0, round(x), round(y), round(width), round(height),
                          0x10 | (0 if width else 1) | (0 if front else 4))

    def obey(self, line):
        order = json.loads(line)
        do, name = order["do"], order.get("name", "")
        if do == "end":
            return QApplication.quit()
        if do == "open":
            window = self.windows[name] = Page(order.get("title", "A quiet evening - Browser"), order.get("plain", False))
            window.winId()
            self.place(name, *order["rect"])
            user.ShowWindow(int(window.winId()), 4)
            window.show()
            self.place(name, *order["rect"])
            to_front(int(window.winId()))
            if order.get("picture"):  # what it looks like by itself, once it has its size
                QTimer.singleShot(400, lambda: self.save_look(int(window.winId()), order["picture"]))
        elif do == "drag":  # in a straight line, as with the mouse
            self.place(name, *order["start"])
            self.drags[name] = time.perf_counter(), order["seconds"], order["start"], order["end"]
            self.timer.start()
        elif do == "front":
            to_front(int(self.windows[name].winId()))
        elif do == "minimize":
            user.ShowWindow(int(self.windows[name].winId()), 7)
        elif do == "restore":
            user.ShowWindow(int(self.windows[name].winId()), 4)
            to_front(int(self.windows[name].winId()))
        self.tell(name, do)
        if do == "close":
            self.windows.pop(name).close()

    def drag(self):
        now = time.perf_counter()
        for name, (since, seconds, start, end) in list(self.drags.items()):
            part = min(1.0, (now - since) / seconds)
            self.place(name, *(a + (b - a) * part for a, b in zip(start, end)), front=False)
            self.tell(name, "drag")
            if part == 1:
                del self.drags[name]
        if not self.drags:
            self.timer.stop()


if __name__ == "__main__":
    os.environ["QT_QPA_PLATFORM"] = "windows"  # these are really shown
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    desk = Desk()
    print(json.dumps({"what": "ready"}), flush=True)
    app.exec()
