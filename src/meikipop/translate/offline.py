# meikipop/translate/offline.py
"""Free offline translation that runs on this PC (no key, no limits, nothing sent online).

Models: Gemma 4 12B ("Best Quality"), E4B ("Balanced") and E2B ("Lightweight") by Google, all Apache-2.0.
        People who already had Hy-MT3-1.8B by Tencent (Apache-2.0) keep it as "Original".
Engine: llama.cpp (MIT), the official Windows build. It uses the graphics card through Vulkan and
        falls back to the processor.

Both are downloaded once, after the user agreed, into Moji's data folder and checked against known
checksums. The engine is a small background program that only this PC can reach. It is closed when
Moji closes, and after a few idle minutes to give the graphics memory back.
"""
import atexit
import contextlib
import hashlib
import json
import logging
import os
import re
import secrets
import shutil
import socket
import statistics
import subprocess
import sys
import threading
import time
import zipfile
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import requests
from requests.adapters import HTTPAdapter

from meikipop.config.config import config
from meikipop.utils import full_speed
from meikipop.utils.graphics import graphics_memory, on_battery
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


@dataclass(frozen=True)
class Model:
    title: str
    file: dict
    size: int        # bytes to download
    memory: str      # graphics memory it uses, measured
    speed: str       # time for one line, measured (see gui/quality_picker.py)
    prompts: str     # which wording it understands: "gemma" or "hunyuan"


MODELS = {  # best first, which is also the order in Settings
    "best": Model("Best Quality", {
        "url": "https://huggingface.co/google/gemma-4-12B-it-qat-q4_0-gguf/resolve/"
               "29d097773436b69ff9feafd636ab4cf873786537/gemma-4-12b-it-qat-q4_0.gguf",
        "sha256": "93567e57a8fe10b23569b9d9ec38cd005deedf71e29477c421a4b83f418a538b",
        "name": "gemma-4-12b-it-qat-q4_0.gguf"}, 6_975_879_296, "7.9 GB", "about 0.5 s per line", "gemma"),
    "balanced": Model("Balanced", {
        "url": "https://huggingface.co/google/gemma-4-E4B-it-qat-q4_0-gguf/resolve/"
               "4b4a2c1d584be7264f87aac328a1bc739ce81b6c/gemma-4-E4B_q4_0-it.gguf",
        "sha256": "676c35070db6dbe52f93e9c864ee0fba4eddea94b9c875d9cb10daff453fbaee",
        "name": "gemma-4-E4B_q4_0-it.gguf"}, 5_154_941_280, "3.1 GB", "about 0.3 s per line", "gemma"),
    "lightweight": Model("Lightweight", {
        "url": "https://huggingface.co/google/gemma-4-E2B-it-qat-q4_0-gguf/resolve/"
               "675cff42a74c774d6cb76f76d8eacb49b48c9b93/gemma-4-E2B_q4_0-it.gguf",
        "sha256": "fa401b55b07ee70a54c6dae3903c783a6e65064312529ea57175cb5f8dec6634",
        "name": "gemma-4-E2B_q4_0-it.gguf"}, 3_349_516_256, "1.5 GB", "about 0.1 s per line", "gemma"),
    # The only model before the quality setting existed. Kept for people who have it, not offered to others.
    "original": Model("Original", {
        "url": "https://huggingface.co/tencent/Hy-MT3-1.8B-GGUF/resolve/"
               "02969629feae5b30a9c084179517a5de188f8862/Hy-MT3-1.8B-Q4_K_M.gguf",
        "sha256": "bae6e591103654ff43ef0de7d1492f6e6df1f955505f6bb2cc52e86fc399a942",
        "name": "Hy-MT3-1.8B-Q4_K_M.gguf"}, 1_348_432_160, "1.8 GB", "about 0.1 s per line", "hunyuan"),
}
BALANCED_MEMORY = 9.5 * 1024 ** 3   # graphics memory that fits Balanced, the desktop and a demanding game
SPARE_SPACE = 1024 ** 3  # must stay free on the disk after the download
PARALLEL = 24           # text blocks translated at the same time. They share the same memory, so this costs nothing extra
ROOM = 8192             # tokens (parts of words) that all of them have together, with their contexts and answers
SPLIT_FROM = 36         # characters: with the quick model, a longer text is translated sentence by sentence
SHORTEST_PART = 8       # characters
PAGE = 4                # texts at once. From here on, the quick model gets less context, see brief
EXPLAINS_ITSELF = 14    # characters
BRIEF_CONTEXT = 60      # characters
HELD_UP = 0.4           # seconds for the tiny task in wake(). Longer than this: a game needs the graphics card too
WARM_UP = ("設定", "装備を強化する", "夜になると森に霧が出ます", "はい")
START_TIMEOUT = 120     # seconds for the model to load
IDLE_SECONDS = 180      # close the engine this long after translate mode was turned off or Moji was paused
RETRY_SECONDS = 60
AWAKE_FOR = 6           # seconds after the last text in which the graphics card is kept awake for the next one
WAKE_EVERY = 1.2
SLOW = 2.0              # seconds for a short text. This often in a row, something else keeps the graphics card busy
SLOW_TIMES = 8
NOT_DOWNLOADED = "The offline translator isn't downloaded. You can download it in Settings > Translate."

PROMPT = ("Translate the following text into {target}. Note that you should only output the "
          "translated result without any additional explanation:\n\n{text}")
# Tencent's own wording for translating with context
PROMPT_WITH_CONTEXT = ("[Background Information]\n{context}\n\nPlease translate the following text into {target}, "
                       "taking the provided background information into consideration.\n\n[Source Text]\n{text}")
GEMMA_SYSTEM = ("You translate text from a screen (a video game's menus and dialogue, a visual novel, a show or a website) into natural {target}. "
                "The context only helps you understand the text: never translate or repeat it. Reply with the "
                "{target} translation of what is inside <text>, and nothing else. Short texts are often menu items or buttons: "
                "use the usual {target} words for that in games and apps.")
PROMPTS_VERSION = 3     # raise it when the prompts change, so translations that were saved with the old ones aren't used anymore
# If one of these is in an answer, the model repeated its instructions instead of translating
INSTRUCTIONS = ("[Background Information]", "[Source Text]", "Other text on the same screen:", "The sentence before this one:",
                "Previous lines and their translations:", "Please translate the following text")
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


def brief(text, context) -> str:
    """Less context, for a page full of texts. Reading it takes the quick model almost as long as translating, and every text has
    its own. A sentence says enough by itself. A label is clearer next to a few others, and their first words are enough."""
    if len(text) > EXPLAINS_ITSELF:
        return ""
    lines, left = [], BRIEF_CONTEXT
    for line in context.splitlines():
        line = line if line.endswith(":") else line[:EXPLAINS_ITSELF]
        left -= 0 if line.endswith(":") else len(line)
        if left < 0:
            break
        lines.append(line)
    return "\n".join(lines)


def repeats_context(text, answer) -> bool:
    """Whether the model translated the other texts on the screen too: ワー became a list of six menu items."""
    if "\n" in text.strip() or len(text) > 60:
        return False
    lines = [line for line in answer.splitlines() if line.strip()]
    return len(lines) > 1 + text.count("。") or len(answer) > 40 + 12 * len(text)


def sentences(text) -> list:
    """A long text in parts that can be translated at the same time. Next to a game every word has to wait for the graphics
    card, so one long text would hold up a whole page. Short ones, and what stands in quotes, stay together."""
    if len(text) < SPLIT_FROM:
        return [text]
    parts = [""]
    for part in re.findall(r".+?(?:[。！？!?；;]+[」』”’\x22\x27)）】]*|\.(?=\s)|$)", text, re.DOTALL):
        before = parts[-1]
        inside = sum(before.count(c) for c in "「『“（(【") > sum(before.count(c) for c in "」』”）)】")
        if before and (inside or len(before) < SHORTEST_PART or len(part) < SHORTEST_PART):
            parts[-1] += part
        else:
            parts.append(part)
    return [p.strip() for p in parts if p.strip()] or [text]


def recommended() -> str:
    """The best level for this PC, with room left for a game. Best Quality is never picked automatically: it slowed a
    game down in our test, and Balanced was nearly as accurate."""
    return "balanced" if graphics_memory() >= BALANCED_MEMORY else "lightweight"


def build_request(prompts: str, text: str, target: str, context: str = "") -> dict:
    """The part of the request that differs between models."""
    if prompts == "gemma":
        context = f"<context>\n{context}\n</context>\n\n" if context else ""
        return {"messages": [{"role": "system", "content": GEMMA_SYSTEM.format(target=target)},
                             {"role": "user", "content": f"{context}<text>{text}</text>"}],
                "chat_template_kwargs": {"enable_thinking": False}}
    prompt = PROMPT_WITH_CONTEXT if context else PROMPT
    return {"messages": [{"role": "user", "content": prompt.format(target=target, text=text, context=context)}],
            "repeat_penalty": 1.05}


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


class _Dropped(Exception):
    pass


@dataclass
class _Job:
    text: str
    asked: float
    dropped: bool = False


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
        self._loaded = ""        # the level the running engine uses
        self._agreed = ""        # the level that the user said yes to since Moji started
        self._working_on = ""    # the level that is being downloaded or started
        self._busy = 0
        self._room, self._taken = threading.Condition(), 0  # see _space
        self._translated_at = 0.0
        self._last_used = self._worked = 0.0  # when it was needed, and when it really had something to do
        self._short_ones = deque(maxlen=SLOW_TIMES)  # seconds that the latest short texts took
        self.held_up = False  # whether a game keeps the graphics card busy
        self._cancel = threading.Event()  # stops a download or start that is under way
        self._blocked = False    # True while the files are being removed
        self._jobs, self._doing = [], threading.local()  # the texts that are being translated, and which one a thread works on
        self._http = requests.Session()
        self._http.trust_env = False  # never send local traffic through a system proxy
        self._http.mount("http://", HTTPAdapter(pool_maxsize=64))  # keeps a connection for every text of a full screen
        atexit.register(self.stop)

    # ---- state ----
    @staticmethod
    def _model_path(level):
        return os.path.join(BASE_DIR, MODELS[level].file["name"])

    def installed(self, level) -> bool:
        return bool(self._server_path()) and os.path.exists(self._model_path(level))

    def _first_installed(self):
        return next((level for level in MODELS if self.installed(level)), "")

    def level(self) -> str:
        """The level the user chose. Without a choice: what they already have, or the best one for this PC."""
        if config.offline_quality in MODELS:
            return config.offline_quality
        if self._first_installed():
            return self._first_installed()
        # A yes without a level is from before the quality setting, when there was only one model
        return "original" if config.offline_download == "yes" else recommended()

    def usable_level(self) -> str:
        """The level to translate with right now: until the chosen one is downloaded, one that is. "" if none."""
        level = self.level()
        return level if self.installed(level) else self._first_installed()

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
        return not self.installed(self.level())

    def state(self, level=None):
        """What Settings shows for a level: "ready", "busy", "failed" or "missing", and a message for the user."""
        level = level or self.level()
        with self._lock:
            if self._thread and self._thread.is_alive() and self._working_on == level:
                return "busy", self._message
            if self.installed(level):
                return "ready", "Downloaded"
            if self._error and self._working_on == level:
                return "failed", f"The download didn't finish: {self._error}"
            return "missing", "Not downloaded"

    def is_slow(self) -> bool:
        """Whether even short texts take long, most likely because a game needs the graphics card too."""
        return len(self._short_ones) == SLOW_TIMES and statistics.median(self._short_ones) > SLOW

    def is_busy(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def download(self, level=None):
        """The user agreed to this level: choose it and download it in the background, without starting it yet."""
        level = level or self.level()
        with self._lock:
            if self._blocked:
                return
            self._agreed = config.offline_quality = level
            config.offline_download = "yes"
            config.save()
            if not self.is_busy():  # otherwise status() starts it later
                self._start_download(level)

    def _start_download(self, level):
        with self._lock:
            self._working_on = level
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
            level = self.usable_level()
            if self._running() and self._loaded == level:
                failed_lately = self._error and time.time() - self._failed_at < RETRY_SECONDS
                if level != self.level() and config.offline_download == "yes" and not self.is_busy() \
                        and not failed_lately and self._was_agreed_to(self.level()):
                    self._start_download(self.level())  # agreed to, but not finished: get it while translating
                return None
            if self.is_busy():
                return self._message
            if not level:
                if config.offline_download != "yes" and self.needs_download():
                    return NOT_DOWNLOADED
                level = self.level()
            if self._error and self._working_on == level and time.time() - self._failed_at < RETRY_SECONDS:
                return f"Offline translator: {self._error} Retrying in a minute."
            self._cancel.clear()
            self._error = ""
            self.stop()  # it may still use the level from before
            self._working_on = level
            self._message = "Starting the offline translator..."
            self._thread = threading.Thread(target=self._prepare, daemon=True, name="OfflineTranslator")
            self._thread.start()
            return self._message

    def _was_agreed_to(self, level) -> bool:
        """A yes only counts for one model. With another one on this PC, the next needs a yes of its own."""
        return self._agreed == level or os.path.exists(self._model_path(level) + ".part")

    def keep_ready(self):
        """Translate mode is on: load the model before the first text needs it, and don't close it while nothing changes on
        the screen. Never downloads anything."""
        with self._lock:
            self._last_used = time.time()
            ready = self._running() or self._blocked or self.is_busy()
        if not ready and self.usable_level():
            self.status()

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
        level = self._working_on or self.level()
        model, path = MODELS[level], self._model_path(level)
        os.makedirs(BASE_DIR, exist_ok=True)
        need_model = not os.path.exists(path)
        have = os.path.getsize(path + ".part") if os.path.exists(path + ".part") else 0
        needed = max(model.size - have, 0) + SPARE_SPACE
        if need_model and shutil.disk_usage(BASE_DIR).free < needed:
            raise RuntimeError(f"it needs about {needed / 1e9:.0f} GB of free disk space")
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
            self._download(model.file, path, f"Downloading {model.title} (step 2 of 2)")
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
        level = self._working_on or self.level()
        cmd = [self._server_path(), "-m", self._model_path(level), "--host", "127.0.0.1", "--port", str(port),
               "-c", str(ROOM), "--parallel", str(PARALLEL), "--kv-unified", "--jinja", "--no-ui",
               # Every text starts with the same instructions, which are kept and not read again. Without more copies than
               # that, its memory doesn't grow
               "--swa-full", "--cache-ram", "0", "--ctx-checkpoints", "0",
               # In portions, so that the first labels of a menu are done before the last ones have been read
               "-b", "512"] + extra
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        with open(os.path.join(BASE_DIR, "engine.log"), "w", encoding="utf-8") as log:
            proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=log, stderr=log, env=env,
                                    creationflags=flags, cwd=os.path.dirname(self._server_path()))
        job = _kill_with_parent(proc)
        if sys.platform == "win32":  # it has no window, so Windows would run it on the slow cores: a page took 2.4 s instead of 0.7 s
            full_speed.ask(process=int(proc._handle))
        with self._lock:
            self._proc, self._job, self._url, self._loaded = proc, job, "", level
        url = f"http://127.0.0.1:{port}"
        deadline = time.time() + START_TIMEOUT
        while time.time() < deadline and proc.poll() is None:
            try:
                if self._http.get(url + "/health", timeout=2).status_code == 200:
                    self._http.headers["Authorization"] = f"Bearer {key}"
                    self._warm_up(url)
                    self._short_ones.clear()
                    with self._lock:
                        self._last_used = time.time()
                        self._url = url
                    return True
            except requests.RequestException:
                pass
            time.sleep(0.3)
        self.stop()
        return False

    def _warm_up(self, url):
        """The first texts take much longer than later ones, because the graphics card still has to prepare its work and
        the instructions have to be read. So this happens before the user's first text."""
        from meikipop.translate.engines import LANGUAGE_NAMES
        target = LANGUAGE_NAMES.get(config.translate_target_lang, config.translate_target_lang)
        try:
            with ThreadPoolExecutor(PARALLEL) as pool:
                list(pool.map(lambda n: self._ask(url, WARM_UP[n % len(WARM_UP)], target), range(PARALLEL)))
        except (requests.RequestException, KeyError, ValueError) as e:
            logger.warning(f"Offline translator: the first texts may be slow ({e})")

    def wake(self):
        """New text seems to have come up, and it is being read right now. After a pause, the graphics card works at a third of
        its speed for a moment, so it gets something tiny to do until the text is there. See also stay_awake."""
        with self._lock:
            now = time.time()
            if not self._running() or self._busy or now - self._worked < 1:
                return
            self._worked, url = now, self._url

        def work():
            began = time.perf_counter()
            try:
                self._http.post(url + "/v1/chat/completions", timeout=10, json={
                    "temperature": 0, "max_tokens": 12, "ignore_eos": True, **build_request("gemma", "あ", "English")})
                self.held_up = time.perf_counter() - began > HELD_UP
            except requests.RequestException:
                pass  # it was closed meanwhile
        threading.Thread(target=work, daemon=True, name="OfflineWake").start()

    def stay_awake(self):
        """Called again and again in translate mode. While one line follows another, the card doesn't get to rest, so every line
        is translated in half the time. That needs about 30 W more, so it ends soon after the last line."""
        now = time.time()
        if now - self._translated_at < AWAKE_FOR and now - self._worked > WAKE_EVERY and not on_battery():
            self.wake()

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
                if not self.installed(config.offline_quality or "original"):
                    config.offline_quality = ""  # back to whatever is left, or the best one for this PC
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
    @contextlib.contextmanager
    def _space(self, text, context):
        """Wait until there is room for this text: a page of long paragraphs would need too much at the same time."""
        needs = min(ROOM, round(100 + len(context) + 4 * len(text)))
        with self._room:
            self._room.wait_for(lambda: self._taken + needs <= 0.9 * ROOM or not self._taken, 90)
            self._taken += needs
        try:
            yield
        finally:
            with self._room:
                self._taken -= needs
                self._room.notify_all()

    def _translate_one(self, url, text, target_name, context=""):
        answer = self._ask(url, text, target_name, context)
        if answer is None:  # it went on and on: with a very short text, the model sometimes translates its neighbors too
            return self._translate_one(url, text, target_name)
        if context and (any(i in answer for i in INSTRUCTIONS) or repeats_context(text, answer)):  # happens with very short text, like a menu label
            answer = self._ask(url, text, target_name)
        return "" if repeats_context(text, answer) else answer

    def _ask(self, url, text, target_name, context=""):
        """None if a short text got such a long answer that it can't be right."""
        began, job = time.perf_counter(), getattr(self._doing, "job", None)
        is_label = bool(context) and self._loaded == "lightweight" and len(text) <= EXPLAINS_ITSELF
        r = self._post(url + "/v1/chat/completions", timeout=90, **({"stream": True} if job else {}), json={
            **({"stream": True} if job else {}), "temperature": 0, "max_tokens": 6 + 3 * len(text) if is_label else min(1024, 64 + 4 * len(text)),
            **build_request(MODELS[self._loaded or "original"].prompts, text, target_name, context)})
        r.raise_for_status()
        if job is None:
            choice = r.json()["choices"][0]
            answer, ended = choice["message"]["content"], choice.get("finish_reason")
        else:
            answer, ended = self._listen(r, job)
        if is_label and ended == "length":
            return None
        if len(text) <= 20:
            self._short_ones.append(time.perf_counter() - began)
        # Models sometimes repeat the markers around the text, mostly when it's a single letter
        answer = re.sub(r"</?text>|^\s*\[Source Text\]", "", answer or "").strip()
        if target_name == "English":  # the Gemma models often stop in the middle of this word, whatever it is translated from: 卸下, 해제, 装備解除
            answer = re.sub(r"^Une\b", "Unequip", answer)
        return answer

    def _post(self, address, **request):
        """The engine closes connections that weren't used for a few seconds, sometimes just when one is needed again."""
        try:
            return self._http.post(address, **request)
        except requests.ConnectionError:
            if not self._running():
                raise
            return self._http.post(address, **request)

    @staticmethod
    def _listen(response, job):
        """The answer, word by word, so that it can be stopped in between."""
        words, ended = [], None
        with response:
            for line in response.iter_lines():
                if job.dropped:
                    raise _Dropped()  # closing the connection tells the engine to stop working on it
                if line.startswith(b"data: {"):
                    choice = json.loads(line[6:])["choices"][0]
                    words.append(choice["delta"].get("content") or "")
                    ended = choice.get("finish_reason") or ended
                elif line.startswith(b"{"):  # the whole answer in one piece
                    choice = json.loads(line)["choices"][0]
                    words.append(choice["message"]["content"] or "")
                    ended = choice.get("finish_reason")
        return "".join(words), ended

    def drop(self, keep, before):
        """Stop working on texts that were asked for before that time (perf_counter), except these: their page is gone, and the
        next one shouldn't have to wait for them."""
        with self._lock:
            for job in self._jobs:
                job.dropped |= job.asked < before and job.text not in keep

    def translate_many(self, texts, target_name, contexts=None, on_ready=None):
        """One request per text block, so blocks can never get mixed up. `contexts` has one text per block
        that helps to understand it (see describe_context) and isn't translated itself. `on_ready` is told about each one that is done.
        A text that was dropped meanwhile gets None."""
        contexts = contexts or [""] * len(texts)
        quick = self.usable_level() == "lightweight"
        if quick and len(texts) >= PAGE:
            contexts = [brief(t, c) for t, c in zip(texts, contexts)]
        if quick and any(len(sentences(t)) > 1 for t in texts):
            return self._by_sentence(texts, target_name, contexts, on_ready)
        return self._translate_parts(texts, target_name, contexts, on_ready)

    def _by_sentence(self, texts, target_name, contexts, on_ready):
        cut = [sentences(t) for t in texts]
        parts = [(i, n) for i, c in enumerate(cut) for n in range(len(c))]
        answers, left, lock = {}, [len(c) for c in cut], threading.Lock()

        def whole(i):
            found = [answers.get((i, n), "") for n in range(len(cut[i]))]
            return None if None in found else " ".join(found) if all(found) else ""  # rather the original than half of it

        def ready(key, answer):
            with lock:
                answers[key] = answer
                left[key[0]] -= 1
                done = not left[key[0]]
            if done and on_ready and whole(key[0]) is not None:
                on_ready(texts[key[0]], whole(key[0]))
        # Each one is told what was said right before it
        around = ["The sentence before this one:\n" + cut[i][n - 1] if n else contexts[i] for i, n in parts]
        self._translate_parts([cut[i][n] for i, n in parts], target_name, around, None, lambda at, answer: ready(parts[at], answer),
                              [texts[i] for i, n in parts])
        return [whole(i) for i in range(len(texts))]

    def _translate_parts(self, texts, target_name, contexts, on_ready=None, on_part=None, parts_of=None):
        jobs = [_Job(t, time.perf_counter()) for t in parts_of or texts]
        can_stop = len(texts) >= PAGE  # a page that was only seen for a moment. One or two lines are done soon anyway
        with self._lock:
            if not self._running():
                raise RuntimeError("the offline translator isn't running")
            url = self._url
            self._busy += 1
            self._jobs += jobs

        def one(text, context, at):
            self._doing.job = jobs[at] if can_stop else None
            try:
                with self._space(text, context):
                    answer = None if jobs[at].dropped else self._translate_one(url, text, target_name, context)
            except _Dropped:
                answer = None
            finally:
                self._doing.job = None
            if on_ready and answer is not None:
                on_ready(text, answer)
            if on_part:
                on_part(at, answer)
            return answer
        try:
            with ThreadPoolExecutor(min(PARALLEL, max(1, len(texts)))) as pool:
                # The longest first: they take the most time, and a page comes up when all of it is ready
                order = sorted(range(len(texts)), key=lambda i: -len(texts[i]))
                answers = {i: pool.submit(one, texts[i], contexts[i], i) for i in order}
                return [answers[i].result() for i in range(len(texts))]
        finally:
            with self._lock:
                self._busy -= 1
                self._jobs = [j for j in self._jobs if all(j is not k for k in jobs)]
                self._last_used = self._worked = self._translated_at = time.time()


offline_translator = OfflineTranslator()
