# meikipop/translate/offline.py
"""Free offline translation that runs on this PC (no key, no limits, nothing sent online).

Model:  Hy-MT3-1.8B by Tencent (Apache-2.0), a small model made only for translation and trained
        to cope with OCR mistakes.
Engine: llama.cpp (MIT), the official Windows build. It uses the graphics card through Vulkan and
        falls back to the processor.

Both are downloaded once, after the user agreed, into Moji's data folder and checked against known
checksums. The engine is a small background program that only this PC can reach. It is closed when
Moji closes, and after a few idle minutes to give the graphics memory back.
"""
import atexit
import hashlib
import logging
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor

import requests

from meikipop.config.config import config
from meikipop.utils.paths import paths

logger = logging.getLogger(__name__)

BASE_DIR = os.path.join(paths.data_dir, "offline_translator")
OLD_MODELS_DIR = os.path.join(paths.data_dir, "translate_models")  # Argos models, no longer used

ENGINE_TAG = "b12939"
ENGINE_FILE = {
    "url": f"https://github.com/ggml-org/llama.cpp/releases/download/{ENGINE_TAG}/"
           f"llama-{ENGINE_TAG}-bin-win-vulkan-x64.zip",
    "sha256": "c12b1deb323c3ec7158d6c16184fcd701b7da2ec5ad1c7d929c50931d3c14edf",
    "name": "engine.zip",
}
MODEL_FILE = {
    "url": "https://huggingface.co/tencent/Hy-MT3-1.8B-GGUF/resolve/"
           "02969629feae5b30a9c084179517a5de188f8862/Hy-MT3-1.8B-Q4_K_M.gguf",
    "sha256": "bae6e591103654ff43ef0de7d1492f6e6df1f955505f6bb2cc52e86fc399a942",
    "name": "Hy-MT3-1.8B-Q4_K_M.gguf",
}
FREE_SPACE_NEEDED = 2 * 1024 ** 3
PARALLEL = 4            # text blocks translated at the same time
START_TIMEOUT = 120     # seconds for the model to load
IDLE_SECONDS = 180      # close the engine after this long without work
RETRY_SECONDS = 60
NOT_DOWNLOADED = "The offline translator isn't downloaded. You can download it in Settings > Translate."

PROMPT = ("Translate the following text into {target}. Note that you should only output the "
          "translated result without any additional explanation:\n\n{text}")
# Tencent's own wording for translating with context
PROMPT_WITH_CONTEXT = ("[Background Information]\n{context}\n\nPlease translate the following text into {target}, "
                       "taking the provided background information into consideration.\n\n[Source Text]\n{text}")
MAX_CONTEXT = 600       # characters, so a screen full of text can't slow translations down


def describe_context(text, recent=(), nearby=()) -> str:
    """The lines before this one, with their translations, and other text on the screen. "" if there is none."""
    left = MAX_CONTEXT

    def fitting(items):
        nonlocal left
        lines = []
        for item in items:
            left -= len(item)
            if left < 0:
                break
            lines.append(item)
        return lines

    # The newest lines matter most, so they are picked first. They still read best in their own order.
    before = fitting(f"{original} → {translated}" for original, translated in reversed(recent) if original != text)[::-1]
    around = fitting(t for t in nearby if t != text)
    parts = []
    if before:
        parts.append("Previous lines and their translations:\n" + "\n".join(before))
    if around:
        parts.append("Other text on the same screen:\n" + "\n".join(around))
    return "\n\n".join(parts)


def detect_language(text: str) -> str:
    """Rough script check: kana means Japanese, hangul means Korean, plain hanzi means Chinese."""
    if re.search(r'[\u3040-\u30ff]', text):
        return "ja"
    if re.search(r'[\uac00-\ud7af\u1100-\u11ff]', text):
        return "ko"
    if re.search(r'[\u4e00-\u9fff]', text):
        return "zh"
    return "ja"


def _kill_with_parent(proc):
    """Windows: put the engine in a job object, so it dies even if Moji crashes."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class Basic(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                        ("SchedulingClass", wintypes.DWORD)]

        class Extended(ctypes.Structure):
            _fields_ = [("Basic", Basic), ("IoInfo", ctypes.c_uint64 * 6), ("ProcessMemoryLimit", ctypes.c_size_t),
                        ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                        ("PeakJobMemoryUsed", ctypes.c_size_t)]

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateJobObjectW.restype = wintypes.HANDLE
        k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        job = k32.CreateJobObjectW(None, None)
        info = Extended()
        info.Basic.LimitFlags = 0x2000  # kill on job close
        ok = k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)) and \
            k32.AssignProcessToJobObject(job, int(proc._handle))
        if not ok:
            logger.warning(f"Could not tie the offline translator to Moji (error {ctypes.get_last_error()})")
        return job  # Windows closes this handle when Moji ends, which ends the engine
    except Exception as e:
        logger.warning(f"Could not tie the offline translator to Moji: {e}")
        return None


class _Cancelled(Exception):
    pass


class OfflineTranslator:
    """Installs, starts, uses and stops the local translation engine."""

    def __init__(self):
        self._lock = threading.RLock()
        self._thread = None      # the one background install/start job
        self._message = ""       # what that job is doing, shown to the user
        self._error = ""
        self._failed_at = 0.0
        self._proc = None
        self._job = None
        self._url = ""
        self._busy = 0
        self._last_used = 0.0
        self._cancel = threading.Event()  # stops a download or start that is under way
        self._blocked = False    # True while the files are being removed
        self._http = requests.Session()
        self._http.trust_env = False  # never send local traffic through a system proxy
        atexit.register(self.stop)

    # ---- state ----
    @staticmethod
    def _model_path():
        return os.path.join(BASE_DIR, MODEL_FILE["name"])

    @staticmethod
    def _engine_dir():
        return os.path.join(BASE_DIR, f"engine-{ENGINE_TAG}")

    def _server_path(self):
        if sys.platform != "win32":
            return shutil.which("llama-server")
        for root, _, files in os.walk(self._engine_dir()):
            if "llama-server.exe" in files:
                return os.path.join(root, "llama-server.exe")
        return None

    def _running(self):
        return self._proc is not None and self._proc.poll() is None and bool(self._url)

    def needs_download(self):
        if sys.platform != "win32" and not self._server_path():
            return False  # there is nothing to download yet: _install explains what's missing
        return not (self._server_path() and os.path.exists(self._model_path()))

    def state(self):
        """What Settings shows: "ready", "busy", "failed" or "missing", and a message for the user."""
        with self._lock:
            if self._thread and self._thread.is_alive():
                return "busy", self._message
            if not self.needs_download():
                return "ready", "Downloaded. Works without internet."
            if self._error:
                return "failed", f"The download didn't finish: {self._error}"
            return "missing", "Not downloaded. It's about 1.4 GB, once. Your text then stays on this PC."

    def download(self):
        """The user agreed: download in the background, without starting the translator yet."""
        config.offline_download = "yes"
        config.save()
        with self._lock:
            if self._blocked or (self._thread and self._thread.is_alive()):
                return
            self._cancel.clear()
            self._error = ""
            self._message = "Preparing the download..."
            self._thread = threading.Thread(target=self._prepare, args=(False,), daemon=True, name="OfflineTranslator")
            self._thread.start()

    def status(self):
        """None when ready to translate, otherwise a short message. Starts whatever is missing,
        but never downloads anything the user hasn't agreed to."""
        with self._lock:
            if self._blocked:
                return NOT_DOWNLOADED
            if self._running():
                return None
            if self._thread and self._thread.is_alive():
                return self._message
            if config.offline_download != "yes" and self.needs_download():
                return NOT_DOWNLOADED
            if self._error and time.time() - self._failed_at < RETRY_SECONDS:
                return f"Offline translator: {self._error} Retrying in a minute."
            self._cancel.clear()
            self._error = ""
            self._message = "Starting the offline translator..."
            self._thread = threading.Thread(target=self._prepare, daemon=True, name="OfflineTranslator")
            self._thread.start()
            return self._message

    def _prepare(self, start=True):
        try:
            self._install()
            if not start:
                return
            self._start()
            threading.Thread(target=self._watch_idle, daemon=True, name="OfflineIdle").start()
        except _Cancelled:
            logger.info("Offline translator: stopped because its files are being removed.")
        except Exception as e:
            logger.exception("Offline translator could not start")
            self._error = str(e).rstrip(".") + "."
            self._failed_at = time.time()

    # ---- install ----
    def _install(self):
        os.makedirs(BASE_DIR, exist_ok=True)
        need_model = not os.path.exists(self._model_path())
        if need_model and shutil.disk_usage(BASE_DIR).free < FREE_SPACE_NEEDED:
            raise RuntimeError("needs about 2 GB of free disk space")
        if not self._server_path():
            if sys.platform != "win32":
                raise RuntimeError("needs llama-server installed on this system")
            archive = os.path.join(BASE_DIR, ENGINE_FILE["name"])
            self._download(ENGINE_FILE, archive, "Downloading the offline translator (step 1 of 2)")
            tmp = self._engine_dir() + ".tmp"
            shutil.rmtree(tmp, ignore_errors=True)
            with zipfile.ZipFile(archive) as z:
                z.extractall(tmp)
            shutil.rmtree(self._engine_dir(), ignore_errors=True)
            os.replace(tmp, self._engine_dir())
            os.remove(archive)
            if not self._server_path():
                raise RuntimeError("the downloaded engine is incomplete")
        if need_model:
            self._download(MODEL_FILE, self._model_path(), "Downloading the offline translator (step 2 of 2)")
        self._remove_old_models()

    def _download(self, spec, dest, label):
        """Resumable download; the file only gets its final name once the checksum matches."""
        part = dest + ".part"
        have = os.path.getsize(part) if os.path.exists(part) else 0
        self._message = f"{label}: starting. This happens once."
        logger.info(f"{label}: {spec['url']}")
        headers = {"Range": f"bytes={have}-"} if have else {}
        try:
            with requests.get(spec["url"], stream=True, timeout=30, headers=headers) as r:
                if r.status_code != 416:  # 416: the partial file is already complete
                    r.raise_for_status()
                    if r.status_code != 206:
                        have = 0
                    total = have + int(r.headers.get("content-length", 0))
                    with open(part, "ab" if have else "wb") as f:
                        for chunk in r.iter_content(1 << 20):
                            if self._cancel.is_set():
                                raise _Cancelled()
                            f.write(chunk)
                            have += len(chunk)
                            if total:
                                self._message = f"{label}: {min(99, have * 100 // total)}%. This happens once."
        except requests.RequestException as e:
            logger.error(f"Download failed: {e}")
            raise RuntimeError("the download was interrupted; it will continue where it stopped") from e
        self._message = "Checking the download..."
        digest = hashlib.sha256()
        with open(part, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                digest.update(chunk)
        if digest.hexdigest() != spec["sha256"]:
            os.remove(part)
            raise RuntimeError("the download was damaged and has to start over")
        os.replace(part, dest)

    @staticmethod
    def _remove_old_models():
        """Free the space used by the previous (Argos) offline models."""
        if not os.path.isdir(OLD_MODELS_DIR):
            return
        for name in os.listdir(OLD_MODELS_DIR):
            folder = os.path.join(OLD_MODELS_DIR, name)
            if re.fullmatch(r"[a-z]{2}_[a-z]{2}", name) and \
                    os.path.exists(os.path.join(folder, "sentencepiece.model")):
                shutil.rmtree(folder, ignore_errors=True)
        try:
            os.rmdir(OLD_MODELS_DIR)
        except OSError:
            pass  # something else is in there: leave it

    # ---- run ----
    def _start(self):
        for extra, where in (([], "graphics card"), (["-ngl", "0", "--device", "none", "-t", "4"], "processor")):
            if self._cancel.is_set():
                raise _Cancelled()
            self._message = "Loading the offline translator..."
            if self._launch(extra):
                logger.info(f"Offline translator ready ({where} mode).")
                return
            logger.warning(f"Offline translator did not start in {where} mode.")
        raise RuntimeError("the engine wouldn't start (details are in offline_translator\\engine.log)")

    def _launch(self, extra):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        key = secrets.token_hex(16)
        env = dict(os.environ, LLAMA_API_KEY=key)  # not on the command line, where other programs can read it
        cmd = [self._server_path(), "-m", self._model_path(), "--host", "127.0.0.1", "--port", str(port),
               "-c", "8192", "--parallel", str(PARALLEL), "--jinja", "--no-ui", "--cache-ram", "0"] + extra
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        with open(os.path.join(BASE_DIR, "engine.log"), "w", encoding="utf-8") as log:
            proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=log, stderr=log, env=env,
                                    creationflags=flags, cwd=os.path.dirname(self._server_path()))
        job = _kill_with_parent(proc)
        with self._lock:
            self._proc, self._job, self._url = proc, job, ""
        url = f"http://127.0.0.1:{port}"
        deadline = time.time() + START_TIMEOUT
        while time.time() < deadline and proc.poll() is None:
            try:
                if self._http.get(url + "/health", timeout=2).status_code == 200:
                    self._http.headers["Authorization"] = f"Bearer {key}"
                    with self._lock:
                        self._last_used = time.time()
                        self._url = url
                    return True
            except requests.RequestException:
                pass
            time.sleep(0.3)
        self.stop()
        return False

    def stop(self):
        with self._lock:
            proc, self._proc, self._url = self._proc, None, ""
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(5)
            except subprocess.TimeoutExpired:
                proc.kill()

    def block(self):
        """Stop everything and stay stopped, so the files can be removed. Call unblock() afterwards."""
        with self._lock:
            self._blocked = True
            thread = self._thread
        self._cancel.set()
        self.stop()
        if thread:
            thread.join(10)
        self.stop()  # it may just have started

    def unblock(self, removed: bool):
        with self._lock:
            self._blocked = False
            if removed:
                self._error = ""
                config.offline_download = "ask"

    def _watch_idle(self):
        while True:
            time.sleep(5)
            with self._lock:
                if not self._running():
                    return
                if not self._busy and time.time() - self._last_used > IDLE_SECONDS:
                    logger.info("Offline translator idle: closing it to free memory.")
                    self.stop()
                    return

    # ---- translate ----
    def _translate_one(self, url, text, target_name, context=""):
        prompt = PROMPT_WITH_CONTEXT if context else PROMPT
        r = self._http.post(url + "/v1/chat/completions", timeout=90, json={
            "messages": [{"role": "user", "content": prompt.format(target=target_name, text=text, context=context)}],
            "temperature": 0, "repeat_penalty": 1.05, "max_tokens": min(1024, 64 + 4 * len(text))})
        r.raise_for_status()
        return (r.json()["choices"][0]["message"]["content"] or "").strip()

    def translate_many(self, texts, target_name, contexts=None):
        """One request per text block, so blocks can never get mixed up. `contexts` has one text per block
        that helps to understand it (see describe_context) and isn't translated itself."""
        contexts = contexts or [""] * len(texts)
        with self._lock:
            if not self._running():
                raise RuntimeError("the offline translator isn't running")
            url = self._url
            self._busy += 1
        try:
            with ThreadPoolExecutor(PARALLEL) as pool:
                return list(pool.map(lambda t, c: self._translate_one(url, t, target_name, c), texts, contexts))
        finally:
            with self._lock:
                self._busy -= 1
                self._last_used = time.time()


offline_translator = OfflineTranslator()
