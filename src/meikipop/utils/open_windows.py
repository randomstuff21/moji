# meikipop/utils/open_windows.py
"""Which windows are open, where they are and which one is in front, as Windows itself knows it.

Translate mode uses this to tell "a window or another tab covers the text" apart from "the subtitle changed".
It takes about 0.2 ms, so it can be asked at every look at the screen."""
import ctypes
import logging
import sys
from typing import NamedTuple

logger = logging.getLogger(__name__)

CLICK_THROUGH = 0x20     # WS_EX_TRANSPARENT: overlays such as Moji's own translations
LAYERED = 0x80000        # WS_EX_LAYERED
see_through = set()     # ids of Moji's own windows that are left out of screenshots, so they cover nothing
_api = None


class Window(NamedTuple):
    id: int
    rect: tuple          # left, top, right, bottom in physical pixels, like screenshots
    title: str


def _load():
    from ctypes import wintypes
    user, dwm = ctypes.WinDLL("user32"), ctypes.WinDLL("dwmapi")
    callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    for name, types in (("IsWindowVisible", [wintypes.HWND]), ("IsIconic", [wintypes.HWND]),
                        ("GetWindowLongW", [wintypes.HWND, ctypes.c_int]),
                        ("GetWindowRect", [wintypes.HWND, ctypes.c_void_p]),
                        ("InternalGetWindowText", [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]),
                        ("GetLayeredWindowAttributes", [wintypes.HWND] + [ctypes.c_void_p] * 3),
                        ("EnumWindows", [callback, wintypes.LPARAM])):
        getattr(user, name).argtypes = types
    dwm.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
    return user, dwm, callback, wintypes


def _describe(handle):
    """The window, or None if nothing of it can be seen."""
    user, dwm, _, types = _api
    if not user.IsWindowVisible(handle) or user.IsIconic(handle):
        return None
    style = user.GetWindowLongW(handle, -20)
    if style & CLICK_THROUGH:
        return None
    cloaked = types.DWORD()  # apps that Windows keeps open but doesn't draw, for example on another desktop
    dwm.DwmGetWindowAttribute(handle, 14, ctypes.byref(cloaked), 4)
    if cloaked.value:
        return None
    if style & LAYERED:
        alpha, flags = ctypes.c_ubyte(), types.DWORD()
        if user.GetLayeredWindowAttributes(handle, None, ctypes.byref(alpha), ctypes.byref(flags)) and \
                flags.value & 2 and not alpha.value:
            return None  # fully see-through
    rect = types.RECT()
    if dwm.DwmGetWindowAttribute(handle, 9, ctypes.byref(rect), ctypes.sizeof(rect)):  # without the shadow around it
        user.GetWindowRect(handle, ctypes.byref(rect))
    if rect.right - rect.left < 2 or rect.bottom - rect.top < 2:
        return None
    title = ctypes.create_unicode_buffer(256)
    user.InternalGetWindowText(handle, title, 256)  # never waits for a program that hangs
    return Window(handle, (rect.left, rect.top, rect.right, rect.bottom), title.value)


def open_windows() -> tuple:
    """All windows that can be seen, the front one first. Empty if this system can't tell."""
    global _api
    if sys.platform != "win32":
        return ()
    found = []
    try:
        _api = _api or _load()

        def add(handle, _):
            window = None if handle in see_through else _describe(handle)
            if window:
                found.append(window)
            return True
        _api[0].EnumWindows(_api[2](add), 0)
    except Exception:
        logger.debug("Could not list the open windows", exc_info=True)
        return ()
    return tuple(found)
