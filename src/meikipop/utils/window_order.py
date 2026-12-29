# meikipop/utils/window_order.py
"""Puts Moji's translations directly above the window that they belong to, in Windows' own order of windows.

Whatever is in front of that window is then in front of the translations too. Windows itself covers them, in the same picture,
also while something is dragged. Nothing here changes the other window or its program: only Moji's own windows are moved."""
import ctypes
import logging
import sys

from meikipop.utils import followed_window

logger = logging.getLogger(__name__)

TOP, TOPMOST, NOT_TOPMOST = 0, -1, -2
KEEP = 0x1 | 0x2 | 0x10 | 0x200 | 0x400   # size, place, no focus, not its owner, and it isn't asked first
ABOVE_ALL = 0x8                           # WS_EX_TOPMOST
# What Windows tells about: another window in front, the order changed, a window was shown, hidden, moved, minimized or cloaked
EVENTS = (0x0003, 0x0003), (0x0016, 0x0017), (0x8001, 0x8004), (0x800B, 0x800B), (0x8017, 0x8018)
MOVED = 0x800B
_user = None


def _load():
    global _user
    if _user is None:
        user = ctypes.WinDLL("user32")
        handle, number = ctypes.c_void_p, ctypes.c_int
        for name, result, types in (("GetWindow", handle, [handle, ctypes.c_uint]), ("IsWindow", number, [handle]),
                                    ("IsWindowVisible", number, [handle]), ("GetWindowLongW", ctypes.c_long, [handle, number]),
                                    ("SetWindowPos", number, [handle, handle] + [number] * 4 + [ctypes.c_uint]),
                                    ("FindWindowW", handle, [ctypes.c_wchar_p, ctypes.c_wchar_p]),
                                    ("GetWindowThreadProcessId", ctypes.c_ulong, [handle, ctypes.c_void_p]),
                                    ("SetWinEventHook", handle, [ctypes.c_uint, ctypes.c_uint, handle, handle] + [ctypes.c_ulong] * 3),
                                    ("UnhookWinEvent", number, [handle])):
            function = getattr(user, name)
            function.restype, function.argtypes = result, types
        _user = user
    return _user


def _is_above_all(window) -> bool:
    return bool(_load().GetWindowLongW(window, -20) & ABOVE_ALL)


def desktop():
    """The window behind all others, which holds the icons."""
    return _load().FindWindowW("Progman", None)


def is_directly_above(own, target, others=()) -> bool:
    """Whether nothing that can be seen is between the two. `others`: more windows of Moji that may be there."""
    user = _load()
    window = user.GetWindow(target, 3)
    while window:
        if window == own:
            return True
        if window not in others and user.IsWindowVisible(window):
            return False
        window = user.GetWindow(window, 3)
    return False


def is_behind(own, target) -> bool:
    """Whether the target covers it, so nobody can see it."""
    user = _load()
    window = user.GetWindow(target, 2)  # from there on down
    for _ in range(2000):  # the order may change meanwhile
        if not window or window == own:
            break
        window = user.GetWindow(window, 2)
    return bool(window) and window == own


def put_directly_above(own, target, others=()) -> bool:
    """Returns whether it is there. The other program may move its window at any moment, so look again."""
    user = _load()
    for _ in range(5):
        if not user.IsWindow(target):
            return False
        if _is_above_all(own) and not _is_above_all(target):
            user.SetWindowPos(own, NOT_TOPMOST, 0, 0, 0, 0, KEEP)
        if is_directly_above(own, target, others):
            return _is_above_all(own) <= _is_above_all(target)
        before = user.GetWindow(target, 3)
        while before and before in others:
            before = user.GetWindow(before, 3)
        user.SetWindowPos(own, before or (TOPMOST if _is_above_all(target) else TOP), 0, 0, 0, 0, KEEP)
    return is_directly_above(own, target, others)


def place(own, left, top):
    """Exactly there, in pixels of the screen. Qt only knows whole units of its own, which are larger on most screens."""
    _load().SetWindowPos(own, None, left, top, 0, 0, KEEP & ~0x2 | 0x4)


def cloak(own, hidden: bool):
    """Hides one of Moji's own windows, or shows it again, from one picture to the next. Unlike a hidden window, it can be
    painted and put in its place before anybody sees it."""
    value = ctypes.c_int(hidden)
    ctypes.WinDLL("dwmapi").DwmSetWindowAttribute(ctypes.c_void_p(own), 13, ctypes.byref(value), 4)


def frame_of(window):
    """Where a window can be seen, without its shadow: (left, top, right, bottom). None if it can't."""
    user = followed_window._load()
    if not user.IsWindow(window) or user.IsIconic(window) or not user.IsWindowVisible(window) or followed_window._is_cloaked(window):
        return None
    rect = followed_window._Rect()
    if followed_window._dwm.DwmGetWindowAttribute(window, 9, ctypes.byref(rect), ctypes.sizeof(rect)):
        return None
    return rect.tuple()


class Listener:
    """Calls `changed(window, moved)` as soon as Windows puts its windows in another order, or one of them comes, goes or moves.
    Belongs to the thread that made it, which has to handle its messages, as Qt does."""

    def __init__(self, changed):
        self.changed, self._hooks = changed, []
        if sys.platform != "win32":
            return
        kind = ctypes.WINFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_long, ctypes.c_long, ctypes.c_ulong, ctypes.c_ulong)
        self._callback = kind(self._heard)  # Windows needs it as long as the hooks are there
        for first, last in EVENTS:
            hook = _load().SetWinEventHook(first, last, None, ctypes.cast(self._callback, ctypes.c_void_p), 0, 0, 0x2)  # not Moji's own
            if hook:
                self._hooks.append(hook)

    def _heard(self, hook, event, window, thing, part, thread, moment):
        if thing == 0 and window:  # the window itself, not something in it or the mouse pointer
            try:
                self.changed(window, event == MOVED)
            except Exception:
                logger.exception("Could not follow the order of the windows")

    def close(self):
        for hook in self._hooks:
            _load().UnhookWinEvent(hook)
        self._hooks = []
