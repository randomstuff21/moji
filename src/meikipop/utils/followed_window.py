# meikipop/utils/followed_window.py
"""The one window that Moji reads if the user chose "Window" instead of a region or the whole screen.

It is remembered by its program and its title, so it is found again after it was closed or Moji was restarted. Nothing
here touches the window or its program: Windows is only asked where it is."""
import ctypes
import difflib
import json
import logging
import os
import re
import sys
import time
from typing import NamedTuple, Optional

from meikipop.config.config import config

logger = logging.getLogger(__name__)

OPEN, MINIMIZED, CLOSED = "open", "minimized", "closed"
SMALLEST = 40            # pixels. A window that is smaller has nothing to read
LOOK_AGAIN = 1.0         # seconds between two searches for a window that was closed
ANY_GAME = "game"         # the setting while no game is open: the first one that comes to the front is chosen
# Programs that people have open next to a game. They can still be chosen by hand
NOT_GAMES = {"chrome", "firefox", "msedge", "brave", "opera", "vivaldi", "arc", "iexplore", "discord", "slack", "teams", "ms-teams", "zoom", "whatsapp",
             "telegram", "line", "kakaotalk", "wechat", "weixin", "qq", "explorer", "notepad", "notepad++", "code", "devenv", "windowsterminal", "cmd",
             "powershell", "pwsh", "conhost", "applicationframehost", "systemsettings", "taskmgr", "steam", "steamwebhelper", "epicgameslauncher",
             "galaxyclient", "battle.net", "obs64", "spotify", "claude", "chatgpt", "winword", "excel", "powerpnt", "outlook", "olk", "onenote",
             "acrobat", "acrord32", "meikipop", "moji", "python", "pythonw"}
NOT_WINDOWS = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Windows.UI.Core.CoreWindow"}  # the desktop and taskbar


class Window(NamedTuple):
    id: int
    program: str         # its file
    kind: str            # what the program itself calls this sort of window
    title: str


class _Rect(ctypes.Structure):
    _fields_ = [(name, ctypes.c_long) for name in ("left", "top", "right", "bottom")]

    def tuple(self):
        return self.left, self.top, self.right, self.bottom


class _Monitor(ctypes.Structure):
    _fields_ = [("size", ctypes.c_ulong), ("whole", _Rect), ("work", _Rect), ("flags", ctypes.c_ulong)]


_user = _dwm = _kernel = None


def _load():
    global _user, _dwm, _kernel
    if _user is None:
        from ctypes import wintypes as w
        user, dwm, kernel = ctypes.WinDLL("user32"), ctypes.WinDLL("dwmapi"), ctypes.WinDLL("kernel32")
        for library, name, result, *types in (
                (user, "IsWindow", w.BOOL, w.HWND), (user, "IsWindowVisible", w.BOOL, w.HWND), (user, "IsIconic", w.BOOL, w.HWND),
                (user, "GetWindowLongW", ctypes.c_long, w.HWND, ctypes.c_int), (user, "GetWindow", w.HWND, w.HWND, w.UINT),
                (user, "GetAncestor", w.HWND, w.HWND, w.UINT), (user, "GetClientRect", w.BOOL, w.HWND, ctypes.c_void_p),
                (user, "ClientToScreen", w.BOOL, w.HWND, ctypes.c_void_p), (user, "MonitorFromWindow", w.HMONITOR, w.HWND, w.DWORD),
                (user, "GetMonitorInfoW", w.BOOL, w.HMONITOR, ctypes.c_void_p),
                (user, "GetClassNameW", ctypes.c_int, w.HWND, w.LPWSTR, ctypes.c_int),
                (user, "InternalGetWindowText", ctypes.c_int, w.HWND, w.LPWSTR, ctypes.c_int),
                (user, "GetWindowThreadProcessId", w.DWORD, w.HWND, ctypes.c_void_p),
                (dwm, "DwmGetWindowAttribute", ctypes.c_long, w.HWND, w.DWORD, ctypes.c_void_p, w.DWORD),
                (kernel, "OpenProcess", w.HANDLE, w.DWORD, w.BOOL, w.DWORD), (kernel, "CloseHandle", w.BOOL, w.HANDLE),
                (kernel, "QueryFullProcessImageNameW", w.BOOL, w.HANDLE, w.DWORD, w.LPWSTR, ctypes.c_void_p)):
            function = getattr(library, name)
            function.argtypes, function.restype = types, result
        _user, _dwm, _kernel = user, dwm, kernel
    return _user


def _text(function, handle, size=256) -> str:
    text = ctypes.create_unicode_buffer(size)
    function(handle, text, size)  # neither of the two ever waits for a program that hangs
    return text.value


def _process(handle) -> int:
    number = ctypes.c_ulong()
    _user.GetWindowThreadProcessId(handle, ctypes.byref(number))
    return number.value


def _program(process: int) -> str:
    """The file of a program. Only its name is asked for, which Windows allows for every program."""
    opened = _kernel.OpenProcess(0x1000, False, process)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not opened:
        return ""
    try:
        path, length = ctypes.create_unicode_buffer(1024), ctypes.c_ulong(1024)
        return path.value if _kernel.QueryFullProcessImageNameW(opened, 0, path, ctypes.byref(length)) else ""
    finally:
        _kernel.CloseHandle(opened)


def _is_cloaked(handle) -> bool:
    """Kept open but not drawn, for example on another virtual desktop."""
    cloaked = ctypes.c_ulong()
    _dwm.DwmGetWindowAttribute(handle, 14, ctypes.byref(cloaked), 4)
    return bool(cloaked.value)


def _describe(handle) -> Window:
    return Window(handle, _program(_process(handle)), _text(_user.GetClassNameW, handle), _text(_user.InternalGetWindowText, handle))


def windows() -> list:
    """The windows that a user would name, as in Alt+Tab, the front one first. Minimized ones too, Moji's own not."""
    if sys.platform != "win32":
        return []
    user, found = _load(), []
    callback = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)

    def add(handle, _):
        if user.IsWindowVisible(handle) and not user.GetWindow(handle, 4) and not user.GetWindowLongW(handle, -20) & 0x80 \
                and _process(handle) != os.getpid() and not _is_cloaked(handle):
            window = _describe(handle)
            if window.title.strip() and window.kind not in NOT_WINDOWS:
                found.append(window)
        return True
    user.EnumWindows(callback(add), None)
    return found


def area_of(handle) -> Optional[dict]:
    """The inside of a window on the monitor that it is on, in physical pixels like screenshots. None if there is nothing to see."""
    user = _load()
    if user.IsIconic(handle) or not user.IsWindowVisible(handle) or _is_cloaked(handle):
        return None
    inside, corner, frame = _Rect(), (ctypes.c_long * 2)(), _Rect()
    if not user.GetClientRect(handle, ctypes.byref(inside)) or not user.ClientToScreen(handle, corner):
        return None
    monitor = _Monitor(size=ctypes.sizeof(_Monitor))
    user.GetMonitorInfoW(user.MonitorFromWindow(handle, 2), ctypes.byref(monitor))
    left, top = corner
    edges = [(left, top, left + inside.right, top + inside.bottom), monitor.whole.tuple()]
    if not _dwm.DwmGetWindowAttribute(handle, 9, ctypes.byref(frame), ctypes.sizeof(frame)):
        edges.append(frame.tuple())  # some programs draw over their whole window, also over its invisible border
    left, top = max(e[0] for e in edges), max(e[1] for e in edges)
    width, height = min(e[2] for e in edges) - left, min(e[3] for e in edges) - top
    return dict(left=left, top=top, width=width, height=height) if min(width, height) >= SMALLEST else None


def find_game() -> Optional[Window]:
    """The window that most likely is the user's game: one that fills its screen, otherwise the one that was used last."""
    found = [(w, area_of(w.id)) for w in windows() if os.path.splitext(os.path.basename(w.program).lower())[0] not in NOT_GAMES]
    found = [(w, area) for w, area in found if area]
    return next((w for w, area in found if fills_screen(w.id, area)), found[0][0] if found else None)


def fills_screen(handle, area) -> bool:
    monitor = _Monitor(size=ctypes.sizeof(_Monitor))
    _load().GetMonitorInfoW(_user.MonitorFromWindow(handle, 2), ctypes.byref(monitor))
    left, top, right, bottom = monitor.whole.tuple()
    return (area["left"], area["top"], area["width"], area["height"]) == (left, top, right - left, bottom - top)


def belongs_to(handle, owner) -> bool:
    """Whether it is that window, or a menu or dialog of it."""
    return handle == owner or sys.platform == "win32" and _load().GetAncestor(handle, 3) == owner


def _plain(title: str) -> str:
    return re.sub(r"[\d\s]+", " ", title).strip().lower()


class FollowedWindow:
    """Keeps track of the chosen window. Asked from several threads, and quick enough to be asked at every look."""

    def __init__(self):
        self._window = None      # as it was last seen
        self._saved = None       # the setting that belongs to
        self._searched = 0.0
        self.state = CLOSED

    @property
    def id(self) -> Optional[int]:
        return self._window.id if self._window and self.state != CLOSED else None

    @property
    def title(self) -> str:
        return self._window.title if self._window else ""

    @property
    def name(self) -> str:
        """Its title, short enough for a button or a message."""
        window = self._window or self._from_settings()
        title = window.title if window else ""
        return title if len(title) <= 40 else title[:39].rstrip() + "…"

    def choose(self, window: Window):
        self._window, self.state, self._searched = window, OPEN, 0.0
        self._saved = config.translate_window = json.dumps(window[1:], ensure_ascii=False)

    def choose_game(self) -> bool:
        """The user plays a game, and Moji finds out which window that is. If none is open, the next one that is counts."""
        game = find_game() if sys.platform == "win32" else None
        if game:
            self.choose(game)
        else:
            self._window, self._saved, self.state, config.translate_window = None, ANY_GAME, CLOSED, ANY_GAME
        return bool(game)

    @property
    def waits_for_game(self) -> bool:
        return config.translate_window == ANY_GAME

    @staticmethod
    def _from_settings() -> Optional[Window]:
        try:
            program, kind, title = json.loads(config.translate_window)
            return Window(0, program, kind, title)
        except (ValueError, TypeError):
            return None

    def area(self) -> Optional[dict]:
        """Where it is now. None while it is minimized or closed."""
        if sys.platform != "win32" or not config.translate_window:
            return None
        if config.translate_window == ANY_GAME:
            now = time.monotonic()
            if self._searched and now - self._searched < LOOK_AGAIN:
                return None
            self._searched = now
            if not self.choose_game():
                return None
        if self._window is None or self._saved != config.translate_window:
            self._window, self._saved, self._searched = self._from_settings(), config.translate_window, 0.0
            if self._window is None:
                return None
        window = self._window
        if not window.id or not _load().IsWindow(window.id) or _text(_user.GetClassNameW, window.id) != window.kind:
            window = self._search()
            if window is None:
                self.state = CLOSED
                return None
        area = area_of(window.id)
        self.state = OPEN if area else MINIMIZED
        title = _text(_user.InternalGetWindowText, window.id)
        if title and title != window.title:  # the page or the level changed. Remember it the way it was last seen
            self._window = window._replace(title=title)
        return area

    def _search(self) -> Optional[Window]:
        """It was closed, or Moji has just started. Only a window that really looks like the same one counts: never
        translate something that the user didn't choose."""
        now = time.monotonic()
        if self._searched and now - self._searched < LOOK_AGAIN:
            return None
        self._searched = now
        was = self._window

        def alike(window):
            return difflib.SequenceMatcher(None, _plain(window.title), _plain(was.title), autojunk=False).ratio()
        same = [w for w in windows() if w.kind == was.kind and os.path.basename(w.program).lower() == os.path.basename(was.program).lower()]
        best = max(same, key=alike, default=None)
        if best is None or alike(best) < 0.6:
            return None
        self._window = best
        logger.info("The chosen window is open.")
        return best


followed_window = FollowedWindow()
