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


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("exe", nargs="?")
    parser.add_argument("--seconds", type=int, default=45, help="give up if Moji is not up by then")
    parser.add_argument("--set", action="append", default=[], metavar="NAME=VALUE")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="moji-start-", ignore_cleanup_errors=True) as folder:
        with open(os.path.join(folder, "dictionary.pkl"), "wb") as f:
            pickle.dump(DICTIONARY, f)
        with open(os.path.join(folder, "config.ini"), "w", encoding="utf-8") as f:
            for section, values in SETTINGS.items():
                values = {**values, **dict(s.split("=", 1) for s in args.set)} if section == "Translate" else values
                f.write(f"[{section}]\n" + "".join(f"{k} = {v}\n" for k, v in values.items()))
        output = os.path.join(folder, "output.txt")
        command = [os.path.abspath(args.exe)] if args.exe else [sys.executable, "-X", "utf8", "-m", "meikipop.main"]
        with open(output, "w", encoding="utf-8") as out:
            app = subprocess.Popen(command, env={**os.environ, "MOJI_DATA_DIR": folder,
                                                    "HF_HOME": os.path.join(folder, "models")}, stdout=out, stderr=out)
        log = os.path.join(folder, "moji.log")

        def read():
            with open(log if os.path.exists(log) else output, encoding="utf-8", errors="replace") as f:
                return f.read()
        try:
            end = time.monotonic() + args.seconds
            while time.monotonic() < end and app.poll() is None and "is running" not in read():
                time.sleep(0.2)
            time.sleep(3)  # for windows that come up a moment later, and early crashes
            running, windows = app.poll() is None, windows_of(children_of(app.pid))
        finally:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(app.pid)], capture_output=True)  # only our own
            app.wait()
        text = read()
        safe = os.path.join(folder, "dictionary.pkl").lower() in text.lower()
        print(text)
        print(f"still running at the end: {running}\nused the temporary folder: {safe}")
        print("windows (title, left, top, width, height):", *(windows or ["none"]), sep="\n  ")
        return 0 if running and safe and "is running" in text else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
