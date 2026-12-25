# meikipop/utils/downloads.py
"""Finds and removes the files Moji downloaded.

Only names listed here are ever deleted, so files the user put next to them survive. A copy of
Screen AI installed by hand (~/.config/screen_ai) is not Moji's and is never touched.
"""
import json
import logging
import os
import re
import shutil
from dataclasses import dataclass

logger = logging.getLogger(__name__)

REMOVING = ".removing"  # files get this ending first, so a half-deleted download is never used
DICTIONARY_NOTE = "dictionary.downloaded.json"
OFFLINE_ENGINE = "offline_engine"


class InUse(Exception):
    """A program still uses the files. Nothing usable was deleted."""


@dataclass
class Download:
    key: str
    name: str
    purpose: str
    paths: list
    size: int


def readable_size(size: int) -> str:
    if size >= 1e9:
        return f"{size / 1e9:.1f} GB"
    if size >= 1e6:
        return f"{size / 1e6:.0f} MB"
    return "less than 1 MB"


def note_downloaded_dictionary(dictionary_path: str):
    """Remember that this exact file came from the internet and not from the user."""
    stat = os.stat(dictionary_path)
    with open(os.path.join(os.path.dirname(dictionary_path), DICTIONARY_NOTE), "w", encoding="utf-8") as f:
        json.dump({"size": stat.st_size, "modified": stat.st_mtime_ns}, f)


def _files_in(path):
    if not os.path.isdir(path):
        return [path]
    return [os.path.join(root, name) for root, _, names in os.walk(path) for name in names]


def _delete(path):
    if os.path.isdir(path):
        shutil.rmtree(path)
    else:
        os.remove(path)


class MojiFiles:
    """Everything Moji keeps on disk. The folders are passed in, so tests can use temporary ones."""

    def __init__(self, data_dir, config_dir, cache_dir, hf_dir=None):
        self.data_dir, self.config_dir, self.cache_dir = str(data_dir), str(config_dir), str(cache_dir)
        data, cache = self.data_dir, self.cache_dir
        version = r"\d+(\.\d+)*"
        meiki = r"models--rtr46--meiki\.(text\.detect|txt\.recognition)\.v0"
        # key, name, what it's for, [(base folder, subfolder, names Moji creates in it)]
        self._known = [
            ("dictionary", "Dictionary", "Word meanings for the lookup popup.",
             [(data, "", rf"dictionary\.pkl(\.part)?|dictionary-[\d-]+\.zip(\.part)?|{re.escape(DICTIONARY_NOTE)}")]),
            ("screen_ai", "Chrome Screen AI", "Reads the text on your screen.",
             [(data, "screen_ai", rf"{version}(\.tmp)?|(windows|linux|mac)[a-z0-9-]*-{version}\.zip(\.part)?")]),
            *((key, f"Offline translator: {name}", "Translates on this PC.",
               [(data, "offline_translator", rf"{model}[\w.-]+\.gguf(\.part)?")])
              for key, name, model in (("offline_best", "Best Quality", "gemma-4-12b"),
                                       ("offline_balanced", "Balanced", "gemma-4-E4B"),
                                       ("offline_lightweight", "Lightweight", "gemma-4-E2B"),
                                       ("offline_original", "Original", "Hy-MT"))),
            # Shared by all models, so it only shows up on its own when no model is left
            (OFFLINE_ENGINE, "Offline translator", "The program that runs the translation models.",
             [(data, "offline_translator", r"engine-b\d+(\.tmp)?|engine\.zip(\.part)?|engine\.log"),
              (data, "translate_models", r"[a-z]{2}_[a-z]{2}")]),
            ("meiki", "Meiki OCR", "Reads the text on your screen if Screen AI can't.",
             [(str(hf_dir), "", meiki), (str(hf_dir), ".locks", meiki)] if hf_dir else []),
            ("mida", "Mida + VOCR6", "An optional, experimental text reader.",
             [(data, os.path.join("models", "mida_vocr6"), r"(mida_l|VOCR6)[\w.]+\.onnx(\.part)?")]),
            ("sources", "Dictionary source files", "Left over from building the dictionary yourself.",
             [(cache, "", r"jmdict_e|kanjidic|ids|frequency")]),
        ]

    # ---- find ----
    @staticmethod
    def _find(base, subfolder, pattern):
        """Things with a known name directly in base/subfolder. Links to somewhere else are skipped."""
        folder = os.path.join(base, subfolder) if subfolder else base
        if not os.path.isdir(folder):
            return []
        expected = os.path.join(os.path.realpath(base), subfolder) if subfolder else os.path.realpath(base)
        found = []
        for name in sorted(os.listdir(folder)):
            path = os.path.join(folder, name)
            if re.fullmatch(rf"({pattern})({re.escape(REMOVING)})?", name) and \
                    os.path.normcase(os.path.realpath(path)) == os.path.normcase(os.path.join(expected, name)):
                found.append(path)
        return found

    def _paths(self, key):
        paths = self._own_paths(key)
        if key.startswith("offline_"):
            others = [k[0] for k in self._known if k[0].startswith("offline_") and k[0] not in (key, OFFLINE_ENGINE)]
            last = not any(self._own_paths(other) for other in others)
            if key == OFFLINE_ENGINE:
                return paths if last else []
            if paths and last:
                paths += self._own_paths(OFFLINE_ENGINE)  # nothing needs it anymore
        return paths

    def _own_paths(self, key):
        paths = [path for place in next(k[3] for k in self._known if k[0] == key) for path in self._find(*place)]
        if key == OFFLINE_ENGINE:  # only real Argos models from older Moji versions
            old = os.path.join(self.data_dir, "translate_models")
            paths = [p for p in paths if os.path.dirname(p) != old
                     or os.path.exists(os.path.join(p, "sentencepiece.model")) or p.endswith(REMOVING)]
        return paths

    def list(self):
        """The downloads that are on this computer right now."""
        found = []
        for key, name, purpose, _ in self._known:
            paths = self._paths(key)
            if paths:
                size = sum(os.path.getsize(f) for p in paths for f in _files_in(p) if os.path.exists(f))
                found.append(Download(key, name, purpose, paths, size))
        return found

    def name(self, key):
        return next(k[1] for k in self._known if k[0] == key)

    def dictionary_may_be_users(self):
        """True unless the dictionary is exactly the file Moji downloaded."""
        path = os.path.join(self.data_dir, "dictionary.pkl")
        if not os.path.exists(path):
            return False
        try:
            with open(os.path.join(self.data_dir, DICTIONARY_NOTE), encoding="utf-8") as f:
                note = json.load(f)
            stat = os.stat(path)
            return (note["size"], note["modified"]) != (stat.st_size, stat.st_mtime_ns)
        except (OSError, ValueError, KeyError, TypeError):
            return True

    # ---- remove ----
    def remove(self, key):
        """Delete one download completely. Raises InUse, without deleting anything, if it's in use."""
        paths = self._paths(key)
        self._move_aside_and_delete(paths)
        for folder in (("screen_ai",), ("offline_translator",), ("translate_models",),
                       ("models", "mida_vocr6"), ("models",)):
            self._remove_if_empty(os.path.join(self.data_dir, *folder))
        if paths:
            logger.info(f"Removed download: {self.name(key)}")

    @staticmethod
    def _move_aside_and_delete(paths):
        moved = []
        try:
            for path in paths:
                for file in _files_in(path):
                    if not os.path.islink(file):
                        open(file, "r+b").close()  # fails for a library that is loaded somewhere
            for path in paths:
                if path.endswith(REMOVING):
                    _delete(path)  # left over from an earlier try
            for path in paths:
                if not path.endswith(REMOVING):
                    os.rename(path, path + REMOVING)
                    moved.append(path)
        except OSError as e:
            for path in moved:
                os.rename(path + REMOVING, path)
            raise InUse(str(e)) from e
        try:
            for path in moved:
                _delete(path + REMOVING)
        except OSError as e:
            raise InUse(str(e)) from e

    @staticmethod
    def _remove_if_empty(folder):
        real = os.path.join(os.path.realpath(os.path.dirname(folder)), os.path.basename(folder))
        if os.path.normcase(os.path.realpath(folder)) != os.path.normcase(real):
            return  # a link the user made
        try:
            os.rmdir(folder)
        except OSError:
            pass  # not there, or it holds something Moji didn't create

    def remove_all_downloads(self):
        """Returns the names of downloads that are still in use."""
        in_use = []
        for item in self.list():
            try:
                self.remove(item.key)
            except InUse as e:
                logger.warning(f"Could not remove {item.name}: {e}")
                in_use.append(item.name)
        return in_use

    def remove_settings_and_logs(self):
        """For uninstalling: settings with the API keys, logs and small helper files. Returns what is left."""
        left = []
        for folder, pattern in ((self.config_dir, r"config\.ini"), (self.data_dir, r"moji(\.old)?\.log"),
                                (self.cache_dir, r"ui|translations\.db(-journal)?|\.ocr_screencapture_token")):
            for path in self._find(folder, "", pattern):
                try:
                    _delete(path)
                except OSError as e:
                    logger.warning(f"Could not remove {path}: {e}")
                    left.append(path)
        for folder in (self.cache_dir, self.config_dir, self.data_dir):
            self._remove_if_empty(folder)
        return left


def moji_files() -> MojiFiles:
    """The real folders on this computer."""
    from meikipop.utils.paths import paths
    try:
        from huggingface_hub import constants
        # shared by all programs on this PC, so a test must not be able to delete from it
        hf_dir = None if paths.is_test_folder else constants.HF_HUB_CACHE
    except ImportError:
        hf_dir = None
    return MojiFiles(paths.data_dir, os.path.dirname(paths.config_path), paths.cache_dir, hf_dir)


def remove_pending(files: MojiFiles):
    """At startup, before anything is loaded: remove what was in use last time."""
    from meikipop.config.config import config
    waiting = [key for key in config.remove_at_next_start.split(",") if key]
    if not waiting:
        return
    still_waiting = []
    known = [k[0] for k in files._known]
    if "offline" in waiting:  # saved by a version that had only one model
        waiting = [key for key in waiting if key != "offline"] + ["offline_original", OFFLINE_ENGINE]
    for key in waiting:
        if key not in known:
            continue
        try:
            files.remove(key)
            if key == f"offline_{config.offline_quality or 'original'}":
                config.offline_quality = ""
                config.offline_download = "ask"
        except InUse as e:
            logger.warning(f"Could not remove {files.name(key)}, trying again next time: {e}")
            still_waiting.append(key)
    config.remove_at_next_start = ",".join(still_waiting)
    config.save()
