# meikipop/gui/uninstall.py
"""Runs as a separate copy of Moji that uses none of the files, so all of them can be deleted."""
import logging
import os
import sys
import time

from PyQt6.QtWidgets import QApplication

from meikipop.gui import dialogs
from meikipop.utils.downloads import MojiFiles, moji_files

logger = logging.getLogger(__name__)

QUESTION = ("This deletes everything Moji downloaded, your dictionary, your settings and your saved API keys. "
            "It can't be undone.")


def wait_for_exit(pid: int, seconds=30):
    """Wait until the Moji that started us has closed and let go of its files."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = k32.OpenProcess(0x00100000, False, pid)  # only the right to wait for it
        if handle:
            k32.WaitForSingleObject(handle, seconds * 1000)
            k32.CloseHandle(handle)
        return
    end = time.time() + seconds
    while time.time() < end:
        try:
            os.kill(pid, 0)
        except OSError:
            return
        time.sleep(0.1)


def close_log():
    for handler in logging.getLogger().handlers[:]:
        logging.getLogger().removeHandler(handler)
    from meikipop.utils.logger import LogFile
    stream = sys.stdout
    if isinstance(stream, LogFile):
        sys.stdout = sys.stderr = open(os.devnull, "w", encoding="utf-8")
        stream.close()


def run(wait_pid=None, files: MojiFiles = None):
    app = QApplication.instance() or QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setQuitOnLastWindowClosed(False)
    files = files or moji_files()
    if wait_pid:
        wait_for_exit(wait_pid)
    elif not dialogs.ask("Remove everything?", QUESTION, "Remove Everything", "Cancel"):
        return

    while in_use := files.remove_all_downloads():
        if not dialogs.ask("Some files are still in use",
                           "Close any other Moji that is still open, then try again:\n\n"
                           + "\n".join(f"•  {name}" for name in in_use), "Try Again", "Stop", take_focus=False):
            dialogs.tell("Not everything was removed", "Your settings were kept. You can try again in "
                                                       "Settings > Downloads.")
            return
    close_log()
    left = files.remove_settings_and_logs()
    if left:
        text = "These files couldn't be removed. You can delete them yourself:\n\n" + "\n".join(left)
    else:
        text = "Moji's downloads, settings and API keys are gone.\n\nTo finish, delete Moji itself."
        if os.path.isdir(files.data_dir) and any(n != os.path.basename(files.cache_dir)
                                                 for n in os.listdir(files.data_dir)):
            text += f"\n\nFiles that Moji didn't create were left in:\n{files.data_dir}"
    dialogs.tell("Not everything was removed" if left else "Everything was removed", text, take_focus=False)
    files.remove_settings_and_logs()  # showing that message created a few small icons again
