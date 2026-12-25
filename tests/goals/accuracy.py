"""Draws the fixed lines (lines.py) as a game, a story, a film, a website or a manga page would show them. The real OCR
reads the pictures and the real offline translator translates what was read, so a reading mistake counts for both.

    venv/Scripts/python -m tests.goals.accuracy                       writes dist/goals/accuracy.json and pictures
    ... --groups my_groups.json                                       other lines, in the same form as GROUPS"""
import tests  # first: a temporary settings folder, and hands off the mouse

import argparse
import json
import os
import re
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from meikipop.config.config import config
from meikipop.ocr.providers.screenai import provider as screenai
from meikipop.translate import offline, worker
from meikipop.utils.logger import keep_own_output
from tests.goals.lines import GROUPS
from tests.on_screen.measure import letters

OUTPUT = Path(__file__).parents[2] / "dist" / "goals"
W, H = 1600, 900
FONTS = {"ja": "YuGothB.ttc", "zh": "msyhbd.ttc", "ko": "malgunbd.ttf"}
TURNED = str.maketrans({"ー": "｜", "…": "︙", "「": "﹁", "」": "﹂"})  # how these look in vertical text


def font(language, size):
    return ImageFont.truetype(f"C:/Windows/Fonts/{FONTS[language]}", size)


def art(random, darkest=20, brightest=170):
    """A colorful, blurry picture with some shapes, like a scene in a game or film."""
    picture = Image.fromarray(random.integers(darkest, brightest, (9, 16, 3), np.uint8)).resize((W, H), Image.Resampling.BICUBIC)
    draw = ImageDraw.Draw(picture)
    for _ in range(14):
        x, y, r = (int(v) for v in random.integers((0, 0, 20), (W, H, 130)))
        draw.ellipse((x, y, x + r, y + r), fill=tuple(int(v) for v in random.integers(darkest, brightest, 3)))
    return picture.filter(ImageFilter.GaussianBlur(3))


def wrapped(text, f, width):
    rows = [""]
    for part in re.findall(r"\S+\s*", text) if " " in text else text:
        if rows[-1] and f.getlength(rows[-1] + part) > width:
            rows.append("")
        rows[-1] += part
    return [r.rstrip() for r in rows]


def draw_rows(draw, rows, x, y, f, **how):
    """Returns where the text is."""
    step = round(f.size * 1.4)
    boxes = [draw.textbbox((x, y + i * step), row, font=f, **{k: v for k, v in how.items() if k == "stroke_width"}) for i, row in enumerate(rows)]
    for i, row in enumerate(rows):
        draw.text((x, y + i * step), row, font=f, **how)
    return min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)


def draw_bubble(draw, text, x, y, f):
    """Vertical text in a speech bubble, from right to left. Returns where the text is."""
    rows = [text[i:i + 7] for i in range(0, len(text), 7)]
    step, column = round(f.size * 1.08), round(f.size * 1.45)
    width, height = len(rows) * column, max(map(len, rows)) * step
    draw.ellipse((x - width * .45 - 30, y - height * .22 - 20, x + width * 1.45 + 30, y + height * 1.22 + 20), fill="white", outline="black", width=5)
    for i, row in enumerate(rows):
        for n, char in enumerate(row.translate(TURNED)):
            left = x + width - (i + 1) * column + column / 2 - f.getlength(char) / 2
            move = f.size * .55 if char in "、。" else 0  # these sit in the upper right corner
            draw.text((left + move, y + n * step - move), char, font=f, fill="black")
    return x, y, x + width, y + height


def pictures(language, kind, how, texts, random):
    """Yields (picture, [(text, where it is)]). Lines that follow each other each get their own picture."""
    if kind == "manga":  # all bubbles of a page are there at once
        shade = random.integers(150, 235, (H // 6, W // 6), np.uint8)
        page = Image.fromarray(shade).resize((W, H), Image.Resampling.NEAREST).convert("RGB")
        draw, f = ImageDraw.Draw(page), font(language, 46)
        yield page, [(t, draw_bubble(draw, t, 180 + i % 4 * 350 + 20, 190 + i % 2 * 260, f)) for i, t in enumerate(texts)]
        return
    for some in [texts] if how == "screen" else [[t] for t in texts]:
        if kind == "web":
            page = Image.new("RGB", (W, H), "#ffffff")
            draw, f, color = ImageDraw.Draw(page), font(language, 30), "#24292f"
            places = [(120, 130 + i * 170) for i in range(len(some))]
            yield page, [(t, draw_rows(draw, wrapped(t, f, 1200), *at, f, fill=color)) for t, at in zip(some, places)]
        elif kind == "subtitle":
            page = art(random, 30, 230)
            draw, f = ImageDraw.Draw(page), font(language, 52)
            yield page, [(t, draw_rows(draw, wrapped(t, f, 1300), (W - f.getlength(t)) / 2, 770, f, fill="white",
                                       stroke_width=4, stroke_fill="black")) for t in some]
        elif kind == "story" or how == "talk":
            page = art(random)
            draw, f = ImageDraw.Draw(page, "RGBA"), font(language, 40)
            draw.rounded_rectangle((130, 620, W - 130, 850), 18, fill=(14, 18, 34, 225))
            yield page, [(t, draw_rows(draw, wrapped(t, f, 1200), 190, 670, f, fill="#f4f4f4")) for t in some]
        else:  # a game's menu
            page = art(random, 10, 130)
            draw, f = ImageDraw.Draw(page, "RGBA"), font(language, 38)
            draw.rounded_rectangle((90, 80, W - 90, 850), 14, fill=(8, 12, 26, 120))
            yield page, [(t, draw_rows(draw, wrapped(t, f, 1200), 150, 125 + i * 145, f, fill="white")) for i, t in enumerate(some)]


def says(translation, patterns):
    return bool(translation) and not translation.startswith("⚠") and all(
        not re.search(p[1:], translation, re.I) if p.startswith("!") else re.search(p, translation, re.I) for p in patterns)


def measure(groups, save_pictures=True):
    """The real OCR and translator, with the context that Moji would give to it. One result per line."""
    backend, translator, results = screenai.ScreenAiOcr(), offline.offline_translator, []
    config.translate_enabled = True  # the OCR treats some boxes differently then
    for number, (language, kind, how, lines) in enumerate(groups):
        random, recent = np.random.default_rng(number), []
        wanted = dict(lines)
        for n, (picture, places) in enumerate(pictures(language, kind, how, [t for t, _ in lines], random)):
            if save_pictures and n == 0:
                picture.convert("RGB").save(OUTPUT / "accuracy" / f"{number:02}-{language}-{kind}.jpg", quality=80)
            found = {t: [] for t, _ in places}
            for p in backend.scan(picture.convert("RGB")) or []:
                text = worker._clean(p.full_text)
                if not worker._has_source_text(text):
                    continue
                box = p.box
                edges = ((box.center_x - box.width / 2) * W, (box.center_y - box.height / 2) * H,
                         (box.center_x + box.width / 2) * W, (box.center_y + box.height / 2) * H)

                def shared(place):
                    return max(0, min(edges[2], place[2]) - max(edges[0], place[0])) * max(0, min(edges[3], place[3]) - max(edges[1], place[1]))
                best = max(places, key=lambda x: shared(x[1]))
                if shared(best[1]):
                    found[best[0]].append(text)
            texts = [t for parts in found.values() for t in parts]
            if how == "talk" and kind != "manga":
                contexts = [offline.describe_context(t, recent[-worker.RECENT_LINES:]) for t in texts]
            else:
                contexts = [offline.describe_context(t, (), [o for o in texts if o != t][:worker.NEARBY_TEXTS]) for t in texts]
            answers = dict(zip(texts, translator.translate_many(texts, "English", contexts))) if texts else {}
            for text, parts in found.items():
                read, translation = "".join(parts), " ".join(answers[p] for p in parts)
                results.append(dict(language=language, kind=kind, text=text, read=read, translation=translation,
                                    read_right=letters(read) == letters(text), says_it=says(translation, wanted[text])))
                recent.append((read, translation))
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--groups", help="a JSON file with other lines")
    parser.add_argument("--translator", default="balanced", choices=list(offline.MODELS))
    parser.add_argument("--save", default="accuracy.json")
    args = parser.parse_args()
    from tests.on_screen.check import Check
    (OUTPUT / "accuracy").mkdir(parents=True, exist_ok=True)
    keep_own_output()
    groups = json.loads(Path(args.groups).read_text(encoding="utf-8")) if args.groups else GROUPS
    Check.set_up_translator(args.translator)
    try:
        results = measure(groups, save_pictures=True)
    finally:
        offline.offline_translator.stop()
    (OUTPUT / args.save).write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    for r in results:
        if not (r["read_right"] and r["says_it"]):
            what = "misread as " + r["read"] if not r["read_right"] else "translation"
            print(f"  {'wrong ' if not r['says_it'] else 'read  '} {r['language']} {r['kind']:9} {r['text']}  >  {r['translation']!r}  ({what})")
    print(f"{len(results)} lines: {sum(r['read_right'] for r in results)} read correctly, {sum(r['says_it'] for r in results)} translated correctly")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
    sys.stdout.flush()
    os._exit(0)  # the OCR library doesn't always stop by itself
