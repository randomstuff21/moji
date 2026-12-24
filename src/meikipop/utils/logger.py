# meikipop/utils/logger.py
"""Moji's messages. They go to the console, or to moji.log when there is no console (the Windows exe)."""
import faulthandler
import io
import logging
import os
import re
import sys
import threading
import time

from meikipop.utils.paths import paths

TRACE_LEVEL_NUM = 5
logging.addLevelName(TRACE_LEVEL_NUM, "TRACE")

LOG_PATH = os.path.join(paths.data_dir, "moji.log")
MAX_LOG_BYTES = 1_000_000

# logger.info(..., extra=CONSOLE_ONLY) keeps a message out of the log file: use it for text from the
# user's screen, and for messages so frequent that they would push the errors out of the file.
CONSOLE_ONLY = {"console_only": True}

# The part of a web address after "?" can hold an API key or the text being translated.
_QUERY = re.compile(r"(/[^\s?'\"]*)\?[^\s'\")]+")
_KEY_SETTINGS = ("deepl_api_key", "google_cloud_api_key")


def trace(self, message, *args, **kws):
    if self.isEnabledFor(TRACE_LEVEL_NUM):
        self._log(TRACE_LEVEL_NUM, message, args, **kws)


logging.Logger.trace = trace


def hide_private(text):
    """Remove API keys and web address details, so the log file is safe to share."""
    config = getattr(sys.modules.get("meikipop.config.config"), "config", None)  # may not be loaded yet
    for setting in _KEY_SETTINGS:
        key = getattr(config, setting, "").strip()
        if key:
            text = text.replace(key, "[hidden]")
    return _QUERY.sub(r"\1?[hidden]", text)


class LogFile(io.TextIOBase):
    """Stands in for the console. At the size limit it starts over and keeps the previous file as .old.log."""
    encoding = "utf-8"
    errors = "replace"

    def __init__(self, path, max_bytes=MAX_LOG_BYTES):
        self._path = path
        self._max_bytes = max_bytes
        self._limit = max_bytes
        self._lock = threading.RLock()
        self._open()

    def _open(self):
        self._file = open(self._path, "a", encoding=self.encoding, errors=self.errors, buffering=1)
        faulthandler.enable(self._file)  # hard crashes, such as in an OCR library, are written here too

    def writable(self):
        return True

    def write(self, text):
        with self._lock:
            self._file.write(hide_private(text))
            if self._file.tell() > self._limit:
                self._start_over()
        return len(text)

    def flush(self):
        with self._lock:
            if not self._file.closed:
                self._file.flush()

    def _start_over(self):
        faulthandler.disable()
        self._file.close()
        try:
            os.replace(self._path, os.path.splitext(self._path)[0] + ".old.log")
            self._limit = self._max_bytes
        except OSError:  # a second Moji has the file open: keep writing and try again later
            self._limit += self._max_bytes
        self._open()

    def close(self):
        with self._lock:
            if not self._file.closed:
                faulthandler.disable()
                self._file.close()
        super().close()


def start_log_file():
    """Without a console, send everything Moji prints to moji.log. Call this before anything else can fail."""
    # The Windows exe has no console of its own, but it inherits the output of a program that starts it
    windows_exe = sys.platform == "win32" and paths.is_frozen
    if not windows_exe and sys.stdout is not None and sys.stderr is not None:
        return
    try:
        stream = LogFile(LOG_PATH)
        stream.write(f"--- Moji started {time.strftime('%Y-%m-%d %H:%M:%S')} ---\n")
    except OSError:  # Moji should still run when the log can't be written
        stream = open(os.devnull, "w", encoding="utf-8")
    sys.stdout = sys.stderr = stream


def keep_own_output():
    """Call this at the start of every program that loads an OCR engine, before anything is printed."""
    sys.stdout, sys.stderr = _own_copy(sys.stdout), _own_copy(sys.stderr)


def _own_copy(stream):
    """Give Moji's own output a private copy of the console.

    OCR providers mute their native library by redirecting the process-wide outputs 1 and 2 for a
    moment. Without a private copy, anything Moji prints meanwhile is lost, and in a real Windows
    console it even raises an error that closes the app."""
    try:
        stream.flush()
        return open(os.dup(stream.fileno()), "w", encoding=stream.encoding, errors=stream.errors,
                    buffering=1)
    except (AttributeError, OSError, ValueError):  # there is no console, as in a windowed build
        return stream


def setup_logging():
    from meikipop.config.config import APP_NAME  # not at the top: a broken config.ini must reach the log

    keep_own_output()
    to_file = isinstance(sys.stdout, LogFile)

    log_formatter = logging.Formatter(
        f"%(asctime)s - [%(levelname)-5s] - [{APP_NAME}] - %(message)s",
        datefmt='%Y-%m-%d %H:%M:%S' if to_file else '%H:%M:%S'
    )

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(log_formatter)
    if to_file:
        handler.addFilter(lambda record: not getattr(record, "console_only", False))

    logger = logging.getLogger()
    logger.setLevel(logging.INFO)  # logging.INFO or TRACE_LEVEL_NUM

    if logger.hasHandlers():
        logger.handlers.clear()
    logger.addHandler(handler)
