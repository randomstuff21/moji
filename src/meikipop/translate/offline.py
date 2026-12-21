# meikipop/translate/offline.py
"""Free offline translation that runs on your PC (no key, no limits).

Uses the open Argos Translate models (OpenNMT / CTranslate2 format) but runs them directly
with ctranslate2 + sentencepiece, so there's no PyTorch to install. The first time a language
pair is needed, its model (~100 MB) is downloaded once into Moji's data folder.
"""
import json
import logging
import os
import re
import shutil
import threading
import time
import zipfile

import requests

from meikipop.utils.paths import paths

logger = logging.getLogger(__name__)

MODELS_DIR = os.path.join(paths.data_dir, "translate_models")

# Official Argos model files (see github.com/argosopentech/argospm-index)
MODEL_URLS = {
    ("ja", "en"): "https://argos-net.com/v1/translate-ja_en-1_1.argosmodel",
    ("zh", "en"): "https://argos-net.com/v1/translate-zh_en-1_9.argosmodel",
    ("ko", "en"): "https://argos-net.com/v1/translate-ko_en-1_1.argosmodel",
    ("en", "es"): "https://argos-net.com/v1/translate-en_es-1_0.argosmodel",
    ("en", "fr"): "https://argos-net.com/v1/translate-en_fr-1_9.argosmodel",
    ("en", "de"): "https://argos-net.com/v1/translate-en_de-1_3.argosmodel",
}
INDEX_URL = "https://raw.githubusercontent.com/argosopentech/argospm-index/main/index.json"

_SENTENCE_END = re.compile(r'(?<=[。！？!?])\s*|\n+')


def detect_language(text: str) -> str:
    """Rough script check: kana means Japanese, hangul means Korean, plain hanzi means Chinese."""
    if re.search(r'[\u3040-\u30ff]', text):
        return "ja"
    if re.search(r'[\uac00-\ud7af\u1100-\u11ff]', text):
        return "ko"
    if re.search(r'[\u4e00-\u9fff]', text):
        return "zh"
    return "ja"


def is_installed(src: str, tgt: str) -> bool:
    return os.path.exists(os.path.join(MODELS_DIR, f"{src}_{tgt}", "ready"))


def _find_url(src, tgt):
    if (src, tgt) in MODEL_URLS:
        return MODEL_URLS[(src, tgt)]
    try:  # less common pairs: look them up in the official index
        for pkg in requests.get(INDEX_URL, timeout=15).json():
            if pkg.get("from_code") == src and pkg.get("to_code") == tgt:
                return next(l for l in pkg["links"] if l.startswith("http"))
    except Exception as e:
        logger.warning(f"Could not read the offline model index: {e}")
    return None


class _Model:
    def __init__(self, folder):
        import ctranslate2
        import sentencepiece as spm
        meta_path = os.path.join(folder, "metadata.json")
        meta = json.load(open(meta_path, encoding="utf-8")) if os.path.exists(meta_path) else {}
        self.target_prefix = meta.get("target_prefix", "")
        self.sp = spm.SentencePieceProcessor(model_file=os.path.join(folder, "sentencepiece.model"))
        # Few threads so translating never makes your game stutter
        self.translator = ctranslate2.Translator(os.path.join(folder, "model"), device="cpu",
                                                 compute_type="int8", inter_threads=1, intra_threads=2)

    def translate_many(self, texts):
        # Split each text into sentences, translate everything in one batch, then glue back together
        pieces, owners = [], []
        for i, t in enumerate(texts):
            for s in (x.strip() for x in _SENTENCE_END.split(t)):
                if s:
                    pieces.append(s)
                    owners.append(i)
        if not pieces:
            return [""] * len(texts)
        tokens = [self.sp.encode(p, out_type=str) for p in pieces]
        prefix = [[self.target_prefix]] * len(tokens) if self.target_prefix else None
        results = self.translator.translate_batch(tokens, target_prefix=prefix, beam_size=2,
                                                  replace_unknowns=True, max_batch_size=32)
        out = [[] for _ in texts]
        for owner, res in zip(owners, results):
            hyp = res.hypotheses[0]
            if self.target_prefix and hyp and hyp[0] == self.target_prefix:
                hyp = hyp[1:]
            out[owner].append(self.sp.decode_pieces(hyp).replace("▁", " ").strip())
        return [" ".join(parts) for parts in out]


class OfflineModels:
    """Downloads (once) and loads offline models; shared by the whole app."""

    def __init__(self):
        self._models = {}
        self._lock = threading.Lock()
        self._downloading = {}  # pair -> progress 0..100, or -1 on failure
        self._failed_at = {}
        self.last_error = ""

    def status(self, src, tgt):
        """None if ready, otherwise a short human message (downloading / failed)."""
        if is_installed(src, tgt):
            return None
        progress = self._downloading.get((src, tgt))
        if progress == -1:
            if time.time() - self._failed_at.get((src, tgt), 0) > 60:  # try again a minute later
                self.start_download(src, tgt)
                return f"Retrying the offline {src}→{tgt} download..."
            return f"Couldn't download the offline {src}→{tgt} model ({self.last_error}). Retrying in a minute."
        if progress is None:
            self.start_download(src, tgt)
            progress = 0
        return f"Downloading the free offline translator ({src}→{tgt}) — {progress}%. This happens once."

    def start_download(self, src, tgt):
        pair = (src, tgt)
        if self._downloading.get(pair, -1) != -1:
            return  # already downloading
        self._downloading[pair] = 0
        threading.Thread(target=self._download, args=pair, daemon=True, name=f"Download-{src}-{tgt}").start()

    def _download(self, src, tgt):
        pair = (src, tgt)
        dest = os.path.join(MODELS_DIR, f"{src}_{tgt}")
        tmp_zip = dest + ".download"
        try:
            url = _find_url(src, tgt)
            if not url:
                raise RuntimeError(f"no free offline model exists for {src}→{tgt}")
            os.makedirs(MODELS_DIR, exist_ok=True)
            logger.info(f"Downloading offline translation model {src}->{tgt} from {url}")
            with requests.get(url, stream=True, timeout=30) as r:
                r.raise_for_status()
                total = int(r.headers.get("content-length", 0)) or None
                done = 0
                with open(tmp_zip, "wb") as f:
                    for chunk in r.iter_content(1 << 20):
                        f.write(chunk)
                        done += len(chunk)
                        if total:
                            self._downloading[pair] = min(99, int(done * 100 / total))
            if os.path.exists(dest):
                shutil.rmtree(dest)
            with zipfile.ZipFile(tmp_zip) as z:
                # The archive has one top folder (e.g. translate-ja_en-1_1/); flatten it into dest
                names = z.namelist()
                top = names[0].split("/")[0] + "/" if all(n.startswith(names[0].split("/")[0] + "/") for n in names) else ""
                for name in names:
                    rel = name[len(top):] if top else name
                    if not rel or name.endswith("/"):
                        continue
                    target = os.path.normpath(os.path.join(dest, rel))
                    if not target.startswith(os.path.normpath(dest)):
                        continue  # ignore anything trying to escape the folder
                    os.makedirs(os.path.dirname(target), exist_ok=True)
                    with z.open(name) as srcf, open(target, "wb") as out:
                        shutil.copyfileobj(srcf, out)
            if not os.path.exists(os.path.join(dest, "model")) or \
                    not os.path.exists(os.path.join(dest, "sentencepiece.model")):
                raise RuntimeError("the downloaded model is missing files")
            open(os.path.join(dest, "ready"), "w").close()
            self._downloading.pop(pair, None)
            logger.info(f"Offline translation model {src}->{tgt} installed.")
        except Exception as e:
            self.last_error = str(e)
            self._downloading[pair] = -1
            self._failed_at[pair] = time.time()
            logger.error(f"Offline model download failed ({src}->{tgt}): {e}")
        finally:
            if os.path.exists(tmp_zip):
                os.remove(tmp_zip)

    def get(self, src, tgt):
        with self._lock:
            if (src, tgt) not in self._models:
                self._models[(src, tgt)] = _Model(os.path.join(MODELS_DIR, f"{src}_{tgt}"))
            return self._models[(src, tgt)]


offline_models = OfflineModels()
