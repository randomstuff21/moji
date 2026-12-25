# meikipop/utils/problem_report.py
"""One zip file that helps to find out what went wrong. It is only saved on this PC: the user decides whether to send it.

It never contains keys, translated text, web addresses, window titles or the user's name, and a picture only if they agreed."""
import logging
import os
import platform
import re
import time
import zipfile

from meikipop.config.config import APP_NAME, APP_VERSION, Config, config
from meikipop.utils import timings
from meikipop.utils.graphics import graphics_memory
from meikipop.utils.logger import LOG_PATH, hide_private

logger = logging.getLogger(__name__)

# Only whether these are filled in, never what they are
PRIVATE = {"deepl_api_key", "google_cloud_api_key", "local_ai_url", "translate_window"}


def hide_names(text: str) -> str:
    """Also takes the user's name out of paths such as C:\\Users\\Name."""
    text = hide_private(text)
    home = os.path.expanduser("~")
    for path in {home, home.replace("\\", "/"), home.replace("\\", "\\\\")}:
        text = re.sub(re.escape(path), lambda _: "[home]", text, flags=re.IGNORECASE)
    name = os.path.basename(home)
    return re.sub(rf"(?i)(?<=users[\\/]){re.escape(name)}(?=[\\/])", "[name]", text) if name else text


def describe(monitors=()) -> str:
    memory = graphics_memory()
    lines = [f"{APP_NAME} {APP_VERSION}, {time.strftime('%Y-%m-%d %H:%M')}", platform.platform(),
             f"Graphics memory: {memory / 1024 ** 3:.0f} GB" if memory else "Graphics memory: unknown"]
    lines += [f"Monitor {n}: {width} x {height} at {scale:.0%}" for n, (width, height, scale) in enumerate(monitors, 1)]
    lines += ["", "How long things took"] + (timings.summary() or ["Nothing was translated since Moji started."])
    for section, settings in Config._SCHEMA.items():
        lines += ["", section]
        for key in settings:
            value = getattr(config, key)
            lines.append(f"{key} = {('(filled in)' if value else '(empty)') if key in PRIVATE else value}")
    return hide_names("\n".join(lines)) + "\n"


def save(folder: str, monitors=(), picture: bytes = b"") -> str:
    """Returns the path of the new file. `picture` is a PNG that the user agreed to add."""
    path = os.path.join(folder, f"Moji problem report {time.strftime('%Y-%m-%d %H-%M-%S')}.zip")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("report.txt", describe(monitors))
        for log in (LOG_PATH, os.path.splitext(LOG_PATH)[0] + ".old.log"):
            try:
                with open(log, encoding="utf-8", errors="replace") as f:
                    z.writestr(os.path.basename(log), hide_names(f.read()))
            except OSError:
                pass  # there is none, for example when Moji was started from a console
        if picture:
            z.writestr("screen.png", picture)
    logger.info("Problem report saved.")
    return path
