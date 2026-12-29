"""SuperTuxKart as a real game to test with: free, open source, without anti-cheat, in Chinese, Japanese and Korean.

It is started with settings of its own, on the screen of the test, and gets key presses only as messages to its own window. So
nothing uses the real mouse or keyboard, and it doesn't matter which window is in front. Get it from https://supertuxkart.net
(the zip for Windows), and put `stk-code`'s contents into "Moji test games/stk" in the documents folder."""
import ctypes
import os
import shutil
import subprocess
import time
from pathlib import Path

from meikipop.utils import followed_window

FOLDER = Path(os.environ.get("MOJI_TEST_GAMES") or Path.home() / "Documents" / "Moji test games")
KEYS = {"up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27, "enter": 0x0D, "escape": 0x1B, "tab": 0x09, "space": 0x20,
        "page_up": 0x21, "page_down": 0x22}
SCAN = {"up": 0x148, "down": 0x150, "left": 0x14B, "right": 0x14D, "enter": 0x1C, "escape": 0x01, "tab": 0x0F, "space": 0x39,
        "page_up": 0x149, "page_down": 0x151}
SETTINGS = """<?xml version="1.0"?>
<stkconfig version="8" >
    <Audio sfx_on="false" music_on="false" />
    <Video real_width="{width}" real_height="{height}" width="{width}" height="{height}" fullscreen="false"
        prev_real_width="{width}" prev_real_height="{height}" prev_fullscreen="false" remember_window_location="true"
        window_x="{x}" window_y="{y}" show_fps="false" max_fps="{fps}" font_size="3" render_driver="{driver}" />
    <enable_internet value="2" />
    <hw_report_enable value="false" />
    <language value="{language}" />
</stkconfig>
"""
PLAYER = """<?xml version="1.0"?>
<players version="1" >
    <current player="Player"/>
    <player name="Player" guest="false" use-frequency="1" icon-filename="1.png" unique-id="1" saved-session="false"
            saved-user="0" saved-token="" last-online-name="" last-was-online="false" remember-password="false" default-kart-color="0">
      <story-mode first-time="false" finished="false" speedrun-finished="false" story-ms="0" speedrun-ms="0"></story-mode>
    </player>
</players>
"""
_user = ctypes.WinDLL("user32")
for _name, _types in dict(PostMessageW=[ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t],
                          SetWindowPos=[ctypes.c_void_p, ctypes.c_void_p] + [ctypes.c_int] * 4 + [ctypes.c_uint],
                          ShowWindow=[ctypes.c_void_p, ctypes.c_int], SetWindowLongW=[ctypes.c_void_p, ctypes.c_int, ctypes.c_long],
                          GetWindowLongW=[ctypes.c_void_p, ctypes.c_int], GetWindow=[ctypes.c_void_p, ctypes.c_uint]).items():
    getattr(_user, _name).argtypes = _types
_user.GetWindow.restype = ctypes.c_void_p
TOP, NO_FOCUS, STAY, KEEP_SIZE, REFRAME = 0, 0x10, 0x02, 0x01, 0x20


def to_front(window):
    """In front of every other normal window, without taking the keyboard from the user. Windows refuses that to a program that
    isn't being used, unless the window lies above the normal ones for an instant."""
    for place in (-1, -2):
        _user.SetWindowPos(window, place, 0, 0, 0, 0, NO_FOCUS | STAY | KEEP_SIZE)


def _window_of(process):
    """The game's window, also while it is hidden."""
    found, load = [], followed_window._load()
    kinds = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)

    def look(handle, _):
        if followed_window._process(handle) == process and \
                followed_window._text(load.GetClassNameW, handle) == "SDL_app" and "Tux" in followed_window._text(load.InternalGetWindowText, handle):
            found.append(handle)
        return True
    load.EnumWindows(kinds(look), None)
    return found[0] if found else None


class Game:
    def __init__(self, language, x, y, width, height, borderless=False, fps=60, name="game"):
        self.folder = FOLDER / "saves" / f"{name}-{language}"
        settings = self.folder / "config-0.10" / "config.xml"
        settings.parent.mkdir(parents=True, exist_ok=True)
        settings.write_text(SETTINGS.format(language=language, x=x, y=y, width=width, height=height, fps=fps,
                                            driver=os.environ.get("MOJI_TEST_DRIVER", "vulkan")), encoding="utf-8")
        (settings.parent / "players.xml").write_text(PLAYER, encoding="utf-8")
        data = FOLDER / "stk"
        hidden = subprocess.STARTUPINFO(dwFlags=subprocess.STARTF_USESHOWWINDOW, wShowWindow=0)
        # Hidden at first: the game can only open on the main screen, and nobody should see it there
        self.process = subprocess.Popen(
            [str(data / "build-x86_64/bin/supertuxkart.exe"), "--windowed", f"--screensize={width}x{height}", "--no-sound"],
            env={**os.environ, "SUPERTUXKART_SAVEDIR": str(self.folder), "SUPERTUXKART_DATADIR": str(data)},
            cwd=data / "build-x86_64/bin", stdout=open(self.folder / "messages.txt", "w"), stderr=subprocess.STDOUT, startupinfo=hidden)
        end = time.monotonic() + 60
        self.window = None
        while time.monotonic() < end and not self.window and self.process.poll() is None:
            time.sleep(0.02)
            self.window = _window_of(self.process.pid)
        if not self.window:
            self.close()
            raise RuntimeError(f"SuperTuxKart didn't start. See {self.folder / 'messages.txt'}")
        self.id = self.window
        if borderless:
            _user.SetWindowLongW(self.id, -16, 0x90000000 - 0x100000000)  # its own window: no title and no border
        _user.SetWindowPos(self.id, TOP, x, y, width if borderless else 0, height if borderless else 0,
                           NO_FOCUS | (REFRAME if borderless else KEEP_SIZE))
        _user.ShowWindow(self.id, 8)  # without the keyboard
        to_front(self.id)

    def press(self, *keys, pause=0.06):
        for key in keys:
            code = SCAN[key]
            about = 1 | (code & 0xFF) << 16 | (code >> 8) << 24
            _user.PostMessageW(self.id, 0x100, KEYS[key], about)
            time.sleep(0.03)
            _user.PostMessageW(self.id, 0x101, KEYS[key], about | 0xC0000000)
            time.sleep(pause)

    def hold(self, key, down=True):
        about = 1 | (SCAN[key] & 0xFF) << 16 | (SCAN[key] >> 8) << 24
        _user.PostMessageW(self.id, 0x100 if down else 0x101, KEYS[key], about if down else about | 0xC0000000)

    def move(self, x, y):
        _user.SetWindowPos(self.id, None, round(x), round(y), 0, 0, NO_FOCUS | KEEP_SIZE | 0x04)

    def minimize(self, on=True):
        _user.ShowWindow(self.id, 7 if on else 4)
        if not on:
            to_front(self.id)

    def point_at(self, x, y, click=False):
        """The game thinks that the mouse is there, in pixels of its window."""
        at = int(y) << 16 | int(x)
        _user.PostMessageW(self.id, 0x200, 0, at)
        if click:
            time.sleep(0.05)
            _user.PostMessageW(self.id, 0x201, 1, at)
            time.sleep(0.05)
            _user.PostMessageW(self.id, 0x202, 0, at)

    def area(self):
        return followed_window.area_of(self.id)

    def close(self):
        self.process.terminate()  # only the one that was started here
        self.process.wait(10)
        if (self.folder / "config-0.10").is_dir():  # up to 100 MB for each round. Only the messages are of use later
            shutil.rmtree(self.folder / "config-0.10", ignore_errors=True)
