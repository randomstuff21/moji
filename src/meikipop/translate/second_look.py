# meikipop/translate/second_look.py
"""Reads a small part of the picture again when the OCR's answer for it is doubtful.

Reading the whole screen once more takes a third of a second or longer, a small part of it takes less than a tenth. The OCR also
reads the same letters a little differently when it gets another cut of the picture, so this is an opinion of its own: it often
sees 図鑑 in a glowing menu as one Korean letter, and once read 88 seconds as 38. Only for OCR engines that run on this PC."""
import re
import unicodedata
from collections import Counter
from dataclasses import replace

from meikipop.ocr.interface import BoundingBox
from meikipop.translate.readings import certainty, is_certain, letters

MARGINS = (3.5, 2.5)    # how much around the text to look at, as a part of its height. In 74 pictures, 図鑑 was read right 72 times
                        # with 3.5, 66 with 2.5 and 60 with 1.7, and never wrongly with both of these
LABELS_PER_READING = 3  # each costs up to two looks, so a page full of doubtful texts is just read once more
TIME_FOR_NUMBERS = 0.15  # seconds for all numbers that jumped. If a whole scoreboard changes, the others are believed
TIME_FOR_LABELS = 0.18  # seconds for all the doubtful texts of a page, because the next reading waits meanwhile
TRIES, TRY_AGAIN_AFTER = 3, 10  # looks at the same text in this many seconds. If that didn't help, it is no text
KANA_OR_KANJI = re.compile(r"[\u3041-\u30fa\u3400-\u9fff]")
KOREAN = re.compile(r"[\uac00-\ud7af]")


def compact(text: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))


def numbers(text: str) -> list:
    return [int(n) for n in re.findall(r"\d+", compact(text)) if len(n) < 10]


def without_numbers(text: str) -> str:
    return re.sub(r"\d+", "0", compact(text))


def is_a_step(old: str, new: str) -> bool:
    """Whether one of the numbers went up or down by one, as in a countdown. Nobody has to look twice at that."""
    a, b = numbers(old), numbers(new)
    different = [abs(x - y) for x, y in zip(a, b) if x != y]
    return len(a) == len(b) and different == [1]


def is_a_jump(old: str, new: str) -> bool:
    """Whether it is the same text with quite another number."""
    return numbers(old) != numbers(new) and without_numbers(old) == without_numbers(new) and not is_a_step(old, new)


def cut_out(img, lines, margin):
    """The part of the picture around these lines, and where it is."""
    x0, y0 = min(r[0] for r in lines), min(r[1] for r in lines)
    x1, y1 = max(r[2] for r in lines), max(r[3] for r in lines)
    space = margin * max(12, min(x1 - x0, y1 - y0) if len(lines) == 1 else (y1 - y0) / len(lines))
    rect = (max(0, int(x0 - 1.5 * space)), max(0, int(y0 - space)),
            min(img.width, int(x1 + 1.5 * space) + 1), min(img.height, int(y1 + space) + 1))
    return img.crop(rect), rect


def on_the_whole(p, rect, size):
    """The same paragraph, with its place in the whole picture."""
    (x0, y0, x1, y1), (width, height) = rect, size

    def moved(box):
        return BoundingBox((x0 + box.center_x * (x1 - x0)) / width, (y0 + box.center_y * (y1 - y0)) / height,
                           box.width * (x1 - x0) / width, box.height * (y1 - y0) / height)
    return replace(p, box=moved(p.box), words=[replace(w, box=moved(w.box)) for w in p.words or []])


def number_of(old: str, first: str, look):
    """Which text is really there, if the number jumped from `old` to `first`. `look` reads it again: look(margin) -> the texts there.
    None: nobody can tell, so what is shown stays for now."""
    votes, written = Counter([compact(first)]), {compact(first): first}
    for margin in MARGINS:
        for text in look(margin):
            if without_numbers(text) == without_numbers(old):
                if compact(text) == compact(old) or is_a_step(old, text):
                    return text  # it goes on as before, so the other reading was wrong
                votes[compact(text)] += 1
                written.setdefault(compact(text), text)
        if votes[compact(first)] > 1:
            return first
    text, count = votes.most_common(1)[0]
    return written[text] if count > 1 else None


def is_foreign(text: str, page: list) -> bool:
    """A Korean letter or two between many Japanese or Chinese texts is one of their characters that was read wrongly."""
    if KANA_OR_KANJI.search(text) or not KOREAN.search(text) or len(compact(text)) > 2:
        return False
    return sum(bool(KANA_OR_KANJI.search(t)) for t in page) >= max(6, 0.8 * len(page))


def is_doubtful(p, page: list) -> bool:
    """Whether the OCR itself wasn't certain, or the text looks like only a part of one."""
    return not is_certain(p) or len(letters(p.full_text)) == 1 or is_foreign(p.full_text, page)


def better(first, look, page: list):
    """What a doubtful text says, if two readings agree on it. None if they don't. look(margin) -> the paragraphs there."""
    readings = [] if is_foreign(first.full_text, page) else [first]
    for margin in MARGINS:
        for p in look(margin):
            text = letters(p.full_text)
            if not text or is_foreign(p.full_text, page):
                continue
            same = [q for q in readings if letters(q.full_text) == text]
            readings.append(p)
            # Both saw the same picture, so they may make the same mistake. And a drawing that looks like one letter always does
            if same and len(text) > 1 and any(map(is_certain, same + [p])):
                return max(same + [p], key=certainty)
    return None
