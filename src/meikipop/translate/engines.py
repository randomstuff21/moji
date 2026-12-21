# meikipop/translate/engines.py
"""Translation engines for Moji's translate mode.

Each engine turns a block of text into another language. Users pick one in
Settings > Translate. Engines that need an API key use the user's own key.
"""
import json
import logging
import re
import threading
import time

import requests

logger = logging.getLogger(__name__)

TIMEOUT = 8

# Shown in Settings. Keys are what we store in config.
SOURCE_LANGUAGES = {"Auto-detect": "auto", "Japanese": "ja", "Chinese": "zh", "Korean": "ko"}
TARGET_LANGUAGES = {"English": "en", "Spanish": "es", "French": "fr", "German": "de",
                    "Portuguese": "pt", "Italian": "it", "Russian": "ru", "Indonesian": "id",
                    "Vietnamese": "vi", "Thai": "th"}


class TranslationError(Exception):
    pass


class ModelNotReady(TranslationError):
    """The offline model is still downloading."""
    pass


class RateLimited(TranslationError):
    """The service said 'too many requests'. Moji backs off and retries later."""
    pass


class Engine:
    NAME = ""
    NEEDS_KEY = False

    def translate(self, text: str, source: str, target: str, api_key: str = "") -> str:
        raise NotImplementedError

    def translate_batch(self, texts, source, target, api_key=""):
        """Translate several bits of text in ONE request: join with line breaks, split the answer back."""
        if len(texts) == 1:
            return [self.translate(texts[0], source, target, api_key)]
        joined = self.translate("\n".join(texts), source, target, api_key)
        parts = [p.strip() for p in joined.split("\n")]
        # Never send extra requests if the lines don't line up; just even them out
        if len(parts) > len(texts):
            parts = parts[:len(texts) - 1] + [" ".join(parts[len(texts) - 1:])]
        while len(parts) < len(texts):
            parts.append("")
        return parts


class GoogleFree(Engine):
    """Google Translate's free web endpoint. No key, but unofficial: it can rate-limit or change."""
    NAME = "Google Translate (free, no key)"

    def translate(self, text, source, target, api_key=""):
        sl = "zh-CN" if source == "zh" else source
        try:
            r = requests.get("https://translate.googleapis.com/translate_a/single",
                             params={"client": "gtx", "sl": sl, "tl": target, "dt": "t", "q": text},
                             timeout=TIMEOUT)
            if r.status_code == 429:
                raise RateLimited("Google's free translator is limiting requests")
            r.raise_for_status()
            data = r.json()
            return "".join(part[0] for part in data[0] if part and part[0])
        except TranslationError:
            raise
        except Exception as e:
            raise TranslationError(f"Google (free) failed: {e}") from e


class DeepL(Engine):
    """DeepL API. Free keys end in ':fx' and use the free endpoint automatically."""
    NAME = "DeepL (your API key)"
    NEEDS_KEY = True

    def translate(self, text, source, target, api_key=""):
        if not api_key:
            raise TranslationError("DeepL needs an API key (Settings > Translate).")
        return self.translate_batch([text], source, target, api_key)[0]

    def translate_batch(self, texts, source, target, api_key=""):
        if not api_key:
            raise TranslationError("DeepL needs an API key (Settings > Translate).")
        host = "api-free.deepl.com" if api_key.strip().endswith(":fx") else "api.deepl.com"
        body = {"text": list(texts), "target_lang": "EN-US" if target == "en" else
                ("PT-BR" if target == "pt" else target.upper())}
        if source != "auto":
            body["source_lang"] = source.upper()
        try:
            r = requests.post(f"https://{host}/v2/translate", json=body, timeout=TIMEOUT,
                              headers={"Authorization": f"DeepL-Auth-Key {api_key.strip()}"})
            if r.status_code == 403:
                raise TranslationError("DeepL rejected the API key.")
            if r.status_code == 456:
                raise TranslationError("DeepL monthly character limit reached.")
            if r.status_code == 429:
                raise RateLimited("DeepL is limiting requests")
            r.raise_for_status()
            return [t["text"] for t in r.json()["translations"]]
        except TranslationError:
            raise
        except Exception as e:
            raise TranslationError(f"DeepL failed: {e}") from e


class GoogleCloud(Engine):
    """Official Google Cloud Translation (v2) with the user's own key."""
    NAME = "Google Cloud (your API key)"
    NEEDS_KEY = True

    def translate(self, text, source, target, api_key=""):
        return self.translate_batch([text], source, target, api_key)[0]

    def translate_batch(self, texts, source, target, api_key=""):
        if not api_key:
            raise TranslationError("Google Cloud needs an API key (Settings > Translate).")
        body = {"q": list(texts), "target": target, "format": "text"}
        if source != "auto":
            body["source"] = "zh-CN" if source == "zh" else source
        try:
            r = requests.post("https://translation.googleapis.com/language/translate/v2",
                              params={"key": api_key.strip()}, json=body, timeout=TIMEOUT)
            if r.status_code == 429:
                raise RateLimited("Google Cloud is limiting requests")
            if r.status_code in (400, 403):
                raise TranslationError(f"Google Cloud rejected the request: {r.text[:150]}")
            r.raise_for_status()
            return [t["translatedText"] for t in r.json()["data"]["translations"]]
        except TranslationError:
            raise
        except Exception as e:
            raise TranslationError(f"Google Cloud failed: {e}") from e


class Offline(Engine):
    """Free, unlimited, runs on this PC. Rougher than DeepL, but never rate-limited."""
    NAME = "Offline (free, on this PC)"

    def translate(self, text, source, target, api_key=""):
        return self.translate_batch([text], source, target, api_key)[0]

    def translate_batch(self, texts, source, target, api_key=""):
        try:
            from meikipop.translate.offline import offline_models, detect_language
            import ctranslate2, sentencepiece  # noqa: F401  (just checking they're installed)
        except ImportError:
            raise TranslationError("Offline translation isn't installed yet. In your Moji folder, "
                                   "run: pip install -e .")
        src = source if source != "auto" else detect_language("".join(texts))
        if src == target:
            return list(texts)
        steps = [(src, target)] if "en" in (src, target) else [(src, "en"), ("en", target)]
        for pair in steps:
            msg = offline_models.status(*pair)
            if msg:
                raise ModelNotReady(msg)
        out = list(texts)
        for pair in steps:
            out = offline_models.get(*pair).translate_many(out)
        return out


class MicrosoftFree(Engine):
    """Microsoft Translator through the free endpoint Microsoft Edge uses. No key.
    Unofficial like free Google, but it takes many lines in one request and is far less strict."""
    NAME = "Microsoft Translator (free, no key)"
    _token = None
    _token_time = 0.0
    _lock = threading.Lock()

    @classmethod
    def _get_token(cls, force=False):
        with cls._lock:
            if force or not cls._token or time.time() - cls._token_time > 8 * 60:
                r = requests.get("https://edge.microsoft.com/translate/auth", timeout=TIMEOUT,
                                 headers={"User-Agent": "Mozilla/5.0"})
                r.raise_for_status()
                cls._token, cls._token_time = r.text.strip(), time.time()
            return cls._token

    def translate(self, text, source, target, api_key=""):
        return self.translate_batch([text], source, target, api_key)[0]

    def translate_batch(self, texts, source, target, api_key=""):
        params = {"api-version": "3.0", "to": target}
        if source != "auto":
            params["from"] = "zh-Hans" if source == "zh" else source
        body = [{"Text": t} for t in texts]
        try:
            for attempt in range(2):
                r = requests.post("https://api-edge.cognitive.microsofttranslator.com/translate",
                                  params=params, json=body, timeout=TIMEOUT,
                                  headers={"Authorization": f"Bearer {self._get_token(force=attempt > 0)}"})
                if r.status_code == 401 and attempt == 0:
                    continue  # token expired: get a fresh one and retry once
                break
            if r.status_code == 429:
                raise RateLimited("Microsoft's free translator is limiting requests")
            r.raise_for_status()
            return [item["translations"][0]["text"] for item in r.json()]
        except TranslationError:
            raise
        except Exception as e:
            raise TranslationError(f"Microsoft (free) failed: {e}") from e


LANGUAGE_NAMES = {"ja": "Japanese", "zh": "Chinese", "ko": "Korean", "en": "English", "es": "Spanish",
                  "fr": "French", "de": "German", "pt": "Portuguese", "it": "Italian", "ru": "Russian",
                  "id": "Indonesian", "vi": "Vietnamese", "th": "Thai"}


class LocalAI(Engine):
    """An AI model running on your own PC (Ollama, LM Studio, llama.cpp server, ...).
    Best wording for game dialogue and slang, free and unlimited; needs a decent GPU."""
    NAME = "Local AI (Ollama / LM Studio)"

    def translate(self, text, source, target, api_key=""):
        return self.translate_batch([text], source, target, api_key)[0]

    def translate_batch(self, texts, source, target, api_key=""):
        from meikipop.config.config import config
        url = config.local_ai_url.rstrip("/") + "/chat/completions"
        src = "the source language" if source == "auto" else LANGUAGE_NAMES.get(source, source)
        tgt = LANGUAGE_NAMES.get(target, target)
        numbered = "\n".join(f"{i + 1}. {t}" for i, t in enumerate(texts))
        prompt = (f"Translate each numbered line from {src} to natural {tgt}. These are pieces of text from a "
                  f"video game, show or website, so keep names, keep it short and keep the tone. Reply with ONLY "
                  f"the translated lines, numbered the same way, one per line, nothing else.\n\n{numbered}")
        try:
            r = requests.post(url, timeout=120, json={
                "model": config.local_ai_model, "temperature": 0.1,
                "messages": [{"role": "system", "content": "You are a precise game and media translator."},
                             {"role": "user", "content": prompt}]})
            r.raise_for_status()
            reply = r.json()["choices"][0]["message"]["content"]
        except requests.ConnectionError:
            raise TranslationError(f"Can't reach your local AI at {config.local_ai_url}. Is Ollama / LM Studio running?")
        except Exception as e:
            raise TranslationError(f"Local AI failed: {e}") from e
        reply = re.sub(r"<think>.*?</think>", "", reply, flags=re.S)  # some models think out loud first
        found = {}
        for line in reply.splitlines():
            m = re.match(r"\s*(\d+)[.)、:]\s*(.*)", line)
            if m:
                found.setdefault(int(m.group(1)), m.group(2).strip())
        if len(texts) == 1 and not found:
            return [reply.strip()]
        return [found.get(i + 1, "") for i in range(len(texts))]


ENGINES = {cls.NAME: cls for cls in (GoogleFree, MicrosoftFree, Offline, LocalAI, DeepL, GoogleCloud)}
DEFAULT_ENGINE = GoogleFree.NAME


def get_engine(name: str) -> Engine:
    return ENGINES.get(name, GoogleFree)()
