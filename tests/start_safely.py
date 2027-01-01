"""Starts the whole app for a check without touching the user's Moji, mouse or screen contents.

    venv/Scripts/python tests/start_safely.py                    the code in this folder
    venv/Scripts/python tests/start_safely.py path/to/Moji.exe   a built app
    ... --set control_bar_enabled=false                          with this setting (can be repeated)

It uses a temporary folder with a tiny dictionary and no hotkeys, and it only scans when a hotkey is held, so it
reads nothing from the screen and downloads nothing. Once Moji is up, it lists Moji's windows, closes that Moji and shows its log.
Windows only."""
import argparse
import ctypes
import os
import pickle
import re
import shutil
import subprocess
import sys
import tempfile
import time
from ctypes import wintypes

DICTIONARY = {"entries": {1: [{"glosses": ["cat"], "pos": ["n"], "tags": []}]},
              "lookup_map": {"猫": [("猫", "ねこ", 5, 1)]}, "kanji_entries": {}, "deconjugator_rules": []}
SETTINGS = {"Settings": {"hotkey": "f24", "auto_scan_mode": "false", "ocr_provider": "owocr (Websocket)"},
            "Translate": {"translate_enabled": "false", "translate_toggle_hotkey": "", "translate_region_hotkey": "",
                          "mode_cycle_hotkey": "", "control_bar_hotkey": "", "offline_download": "no"}}


def children_of(pid):
    """The process and everything it started (the exe starts itself a second time)."""
    out = subprocess.run(["powershell", "-NoProfile", "-Command", "Get-CimInstance Win32_Process | "
                          "ForEach-Object { \"$($_.ProcessId) $($_.ParentProcessId)\" }"],
                         capture_output=True, text=True).stdout
    parents = [tuple(map(int, line.split())) for line in out.splitlines() if len(line.split()) == 2]
    found = {pid}
    while True:
        more = {p for p, parent in parents if parent in found and p != 0} - found
        if not more:
            return found
        found |= more


def windows_of(pids):
    user, found = ctypes.WinDLL("user32"), []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def look(handle, _):
        pid, rect, title = wintypes.DWORD(), wintypes.RECT(), ctypes.create_unicode_buffer(200)
        user.GetWindowThreadProcessId(wintypes.HWND(handle), ctypes.byref(pid))
        if pid.value in pids and user.IsWindowVisible(wintypes.HWND(handle)):
            user.GetWindowRect(wintypes.HWND(handle), ctypes.byref(rect))
            user.GetWindowTextW(wintypes.HWND(handle), title, 200)
            found.append((title.value, rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top))
        return True
    user.EnumWindows(look, 0)
    return found


def is_running(pid):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype, kernel.OpenProcess.argtypes = wintypes.HANDLE, [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.WaitForSingleObject.argtypes, kernel.CloseHandle.argtypes = [wintypes.HANDLE, wintypes.DWORD], [wintypes.HANDLE]
    handle = kernel.OpenProcess(0x100000, False, pid)  # only to ask whether it has ended
    if not handle:
        return ctypes.get_last_error() != 87  # 87: there is no such program. Otherwise it is there, but belongs to somebody else
    running = kernel.WaitForSingleObject(handle, 0) != 0
    kernel.CloseHandle(handle)
    return running


def remove(folder, seconds=15):
    """Windows keeps the files of a program for a moment after it was ended, so one try isn't enough."""
    end = time.monotonic() + seconds
    while os.path.exists(folder):
        shutil.rmtree(folder, ignore_errors=True)
        if time.monotonic() > end:
            break
        time.sleep(0.1)
    return not os.path.exists(folder)


def remove_leftovers():
    """The folders of tests that were killed, so that they couldn't do it themselves. Their names say which program made them."""
    for name in os.listdir(tempfile.gettempdir()):
        made_by = re.fullmatch(r"moji-start-(\d+)-\w+", name)
        if made_by and not is_running(int(made_by[1])):
            remove(os.path.join(tempfile.gettempdir(), name), 0)


class Started:
    """Moji with a temporary folder, for as long as a `with` block runs. `settings`: other values than SETTINGS, as {section: {name:
    value}}. `more(folder)` can put more files there before the start."""

    def __init__(self, command, settings=None, more=None, env=None):
        self.command, self.settings, self.more, self.env = command, settings or {}, more, env or {}

    def __enter__(self):
        remove_leftovers()
        self.folder = folder = tempfile.mkdtemp(prefix=f"moji-start-{os.getpid()}-")
        unpacked = os.path.join(folder, "temp")  # an exe unpacks itself there (_MEI...), 300 MB that stay when it is ended
        os.mkdir(unpacked)
        with open(os.path.join(folder, "dictionary.pkl"), "wb") as f:
            pickle.dump(DICTIONARY, f)
        with open(os.path.join(folder, "config.ini"), "w", encoding="utf-8") as f:
            for section in {**SETTINGS, **self.settings}:
                values = {**SETTINGS.get(section, {}), **self.settings.get(section, {})}
                f.write(f"[{section}]\n" + "".join(f"{k} = {v}\n" for k, v in values.items()))
        if self.more:
            self.more(folder)
        self.output, self.log = os.path.join(folder, "output.txt"), os.path.join(folder, "moji.log")
        with open(self.output, "w", encoding="utf-8") as out:
            self.app = subprocess.Popen(self.command, env={**os.environ, "MOJI_DATA_DIR": folder,
                                        "HF_HOME": os.path.join(folder, "models"), "TEMP": unpacked, "TMP": unpacked, **self.env}, stdout=out, stderr=out)
        return self

    def read(self):
        with open(self.log if os.path.exists(self.log) else self.output, encoding="utf-8", errors="replace") as f:
            return f.read()

    def wait_until_up(self, seconds=45):
        end = time.monotonic() + seconds
        while time.monotonic() < end and self.app.poll() is None and "is running" not in self.read():
            time.sleep(0.2)

    def is_safe(self):
        """Whether it really used the temporary folder."""
        return os.path.join(self.folder, "dictionary.pkl").lower() in self.read().lower()

    def __exit__(self, *error):
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(self.app.pid)], capture_output=True)  # only our own
        self.app.wait()
        self.text = self.read()
        if not remove(self.folder):
            print(f"Could not delete {self.folder}. The next test will try again.", file=sys.stderr)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("exe", nargs="?")
    parser.add_argument("--seconds", type=int, default=45, help="give up if Moji is not up by then")
    parser.add_argument("--set", action="append", default=[], metavar="NAME=VALUE")
    args = parser.parse_args()
    command = [os.path.abspath(args.exe)] if args.exe else [sys.executable, "-X", "utf8", "-m", "meikipop.main"]
    with Started(command, {"Translate": dict(s.split("=", 1) for s in args.set)}) as moji:
        moji.wait_until_up(args.seconds)
        time.sleep(3)  # for windows that come up a moment later, and early crashes
        running, windows = moji.app.poll() is None, windows_of(children_of(moji.app.pid))
        safe = moji.is_safe()
    print(moji.text)
    print(f"still running at the end: {running}\nused the temporary folder: {safe}")
    print("windows (title, left, top, width, height):", *(windows or ["none"]), sep="\n  ")
    return 0 if running and safe and "is running" in moji.text else 1


if __name__ == "__main__":
    from close_together import end_with_me  # started as a file, so `import tests` didn't do it
    end_with_me()
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
