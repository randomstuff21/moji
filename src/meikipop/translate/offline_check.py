# meikipop/translate/offline_check.py
"""`Moji.exe check-offline-translator result.json`: downloads, starts and times the real offline translator.

Used by .github/workflows/offline-translator-check.yml. It uses the same code as the app, and writes to a
file because the Windows exe has no console.
"""
import json
import logging
import time

from meikipop.config.config import config
from meikipop.translate.offline import offline_translator

logger = logging.getLogger(__name__)

SENTENCES = (("Japanese", "駅まで歩いて十分くらいかかります。"),
             ("Chinese", "我昨天在图书馆借了三本书。"),
             ("Korean", "내일 친구와 함께 영화를 보러 갈 거예요."))
LIMIT = 300  # seconds to wait for the translator to start


def _start(translator):
    """Returns the seconds until it can translate."""
    begin = time.perf_counter()
    while message := translator.status():
        if "Retrying" in message:
            raise RuntimeError(message)
        if time.perf_counter() - begin > LIMIT:
            raise RuntimeError(f"not ready after {LIMIT} seconds: {message}")
        time.sleep(0.05)
    return round(time.perf_counter() - begin, 1)


def check(translator=offline_translator, sentences=SENTENCES) -> dict:
    config.offline_download = "yes"  # running this command is the consent; it isn't saved
    config.offline_quality = "lightweight"  # what a PC without a graphics card gets
    result = {"ok": False, "sentences": []}
    try:
        begin = time.perf_counter()
        translator._install()
        result["download_seconds"] = round(time.perf_counter() - begin, 1)
        result["first_start_seconds"] = _start(translator)
        for language, text in sentences:
            begin = time.perf_counter()
            translation = translator.translate_many([text], "English")[0]
            result["sentences"].append({"language": language, "text": text, "translation": translation,
                                        "seconds": round(time.perf_counter() - begin, 1)})
        translator.stop()
        result["next_start_seconds"] = _start(translator)  # it closes when idle, so this happens often
        begin = time.perf_counter()
        translator.translate_many([text for _, text in sentences], "English")
        result["all_together_seconds"] = round(time.perf_counter() - begin, 1)
        result["ok"] = all(s["translation"] for s in result["sentences"])
    except Exception as e:
        logger.exception("The offline translator check failed")
        result["error"] = str(e)
    finally:
        translator.stop()
    return result


def run(result_file: str) -> bool:
    result = check()
    with open(result_file, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    return result["ok"]
