# meikipop/ocr/providers/postprocessing.py
import logging
import re
import statistics
from collections import Counter
from dataclasses import replace
from typing import List, Tuple

from meikipop.config.config import config
from meikipop.ocr.interface import Paragraph, Word, BoundingBox

logger = logging.getLogger(__name__)

JAPANESE_REGEX = re.compile(r'[\u3040-\u30FF\u4E00-\u9FAF]')  # also matches nearly all Chinese
HANGUL_REGEX = re.compile(r'[\u1100-\u11FF\u3130-\u318F\uAC00-\uD7AF]')  # the Korean alphabet

FURIGANA_VERTICAL_WIDTH_THRESHOLD = 0.65
FURIGANA_HORIZONTAL_HEIGHT_THRESHOLD = 0.65


def is_wanted(text: str) -> bool:
    """Whether Moji can use this line. Lookup is a Japanese dictionary. Translate mode also reads Korean."""
    return bool(JAPANESE_REGEX.search(text)) or is_korean(text)


def is_korean(text: str) -> bool:
    """Korean needs the spaces between its words. Japanese and Chinese are joined without any.
    Always False in lookup mode, which only knows Japanese."""
    return config.translate_enabled and bool(HANGUL_REGEX.search(text))


def join_korean_words(lines: List[Paragraph], aspect: float) -> List[Paragraph]:
    """Korean has spaces between its words, and Screen AI often takes them for the end of a line. Joins the parts of a
    row again. `aspect` is the width of the picture divided by its height."""
    parts = [p for p in lines if not p.is_vertical and is_korean(p.full_text)]
    if len(parts) < 2:
        return lines
    result = [p for p in lines if not any(p is o for o in parts)]
    joined: List[Paragraph] = []
    for part in sorted(parts, key=lambda p: p.box.center_x - p.box.width / 2):
        b = part.box
        for i, row in enumerate(joined):
            a, height = row.box, max(row.box.height, b.height)
            gap = ((b.center_x - b.width / 2) - (a.center_x + a.width / 2)) * aspect
            if -0.3 * height < gap < 0.7 * height and abs(a.center_y - b.center_y) < 0.35 * height and \
                    min(a.height, b.height) > 0.65 * height:
                last = row.words[-1]
                words = [*row.words[:-1], replace(last, text=last.text + ' '), *part.words]
                joined[i] = Paragraph(f"{row.full_text} {part.full_text}", words, _merge_bounding_boxes([a, b]), False, row.block)
                break
        else:
            joined.append(part)
    return result + sorted(joined, key=lambda p: p.box.center_y)


def _merge_bounding_boxes(boxes: List[BoundingBox]) -> BoundingBox:
    """Creates a single BoundingBox that encompasses all provided boxes."""
    if not boxes:
        return BoundingBox(0, 0, 0, 0)

    min_x = min(b.center_x - b.width / 2 for b in boxes)
    max_x = max(b.center_x + b.width / 2 for b in boxes)
    min_y = min(b.center_y - b.height / 2 for b in boxes)
    max_y = max(b.center_y + b.height / 2 for b in boxes)

    width = max_x - min_x
    height = max_y - min_y
    center_x = min_x + width / 2
    center_y = min_y + height / 2

    return BoundingBox(center_x, center_y, width, height)


def _is_heading(a: Paragraph, b: Paragraph) -> bool:
    """Whether one of two horizontal lines is clearly larger, such as a title above a description. The height alone doesn't tell:
    it depends on the characters. Their width has to say the same."""
    texts = [re.sub(r"[\W_]", "", p.full_text) for p in (a, b)]
    if min(map(len, texts)) < 6 or any(re.search(r"[0-9A-Za-z]", t) for t in texts):
        return False
    taller, wider = a.box.height / b.box.height, a.box.width / len(a.full_text.strip()) / (b.box.width / len(b.full_text.strip()))
    return min(taller, wider) > 1.2 or max(taller, wider) < 1 / 1.2


PICTURES = re.compile(r"[\u2190-\u2bff\u00a4-\u00b1\u00b4-\u00b8\u00d7\u00f7\u3012\u3013\u30fb\uff0b\uff65+*#|^~<>=]")  # arrows, stars, shapes
CJK = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")


def without_icons(words: List[Word], ends: List[int]) -> List[Word]:
    """An icon beside a label is read as a star, an arrow or a doubtful letter. It isn't a part of the text, so it must be neither
    translated nor covered. `ends` has the positions where the engine saw a gap, as numbers of letters from the start."""
    def is_icon(part):
        text = "".join(w.text for w in part).strip()
        sure = min(w.confidence for w in part)
        return all(PICTURES.match(c) for c in text) or len(text) == 1 and sure < 0.98 and not CJK.match(text)
    first, last = 0, len(words)
    changed = True
    while changed and last - first > 1:
        changed = False
        for size in ({1} | {e - first for e in ends if first < e < last}):
            if 0 < size <= 2 and size < last - first and is_icon(words[first:first + size]):
                first, changed = first + size, True
                break
        if last - first > 1 and is_icon(words[last - 1:last]) and words[last - 1].text.strip() not in "~<>・":
            last, changed = last - 1, True
    return words[first:last]


def _letter_width(line: Paragraph) -> float:
    """The distance between two characters. Japanese, Chinese and Korean ones all take up the same space."""
    steps = [b.box.center_x - a.box.center_x for a, b in zip(line.words, line.words[1:])
             if CJK.match(a.text) and CJK.match(b.text) and not a.text.endswith(" ")]
    return statistics.median(steps) if steps else 0.0


LABEL_GAP = 0.7  # letters of empty space between two labels of a row, at least


def _edges(b: BoundingBox):
    return b.center_x - b.width / 2, b.center_y - b.height / 2, b.center_x + b.width / 2, b.center_y + b.height / 2


def separate_labels(lines: List[Paragraph]) -> List[Paragraph]:
    """Two buttons that stand close beside each other are sometimes read as one line. The space between them doesn't prove it,
    because a sentence may have one too, so what stands around them has to: the second line of one label is centered below
    that label only, or there are more labels in the same row."""
    result = list(lines)
    for line in lines:
        if line.is_vertical or len(line.words) < 4:
            continue
        letter = _letter_width(line)
        gaps = [(_edges(b.box)[0] - _edges(a.box)[2], i) for i, (a, b) in enumerate(zip(line.words, line.words[1:]), 1)]
        cuts = [i for gap, i in gaps if letter and gap > LABEL_GAP * letter]
        parts = [line.words[a:b] for a, b in zip([0, *cuts], [*cuts, len(line.words)])]
        if not cuts or min(sum(bool(CJK.match(w.text)) for w in part) for part in parts) < 2 or \
                not _stands_beside_others(line, parts, lines, letter):
            continue
        # No longer in one block: the engine was wrong about what belongs together here
        result[next(i for i, p in enumerate(result) if p is line)] = None
        result += [Paragraph("".join(w.text for w in part).strip(), [*part[:-1], replace(part[-1], text=part[-1].text.rstrip())],
                             _merge_bounding_boxes([w.box for w in part]), False, line.block) for part in parts]
    return [p for p in result if p is not None]


def join_rows(lines: List[Paragraph]) -> List[Paragraph]:
    """The rows of a list often begin with a name, a wide space and what it does. The engine may give the name as a line of its
    own then. Nothing but a sentence that follows right behind it is joined."""
    result = list(lines)
    for line in lines:
        text, letter = line.full_text.strip(), _letter_width(line)
        if line.is_vertical or len(line.words) < 12 or not letter or not re.search(r"[、。，．,]", text):
            continue
        left, _, _, _ = _edges(line.box)
        for name in result:
            if name is line or name.is_vertical or not 0.75 < name.box.height / line.box.height < 1.33 or len(name.words) > 10 or \
                    abs(name.box.center_y - line.box.center_y) > 0.2 * line.box.height or not CJK.search(name.full_text) or \
                    not 0 <= left - _edges(name.box)[2] <= 1.5 * letter:
                continue
            words = [*name.words[:-1], replace(name.words[-1], text=name.words[-1].text.rstrip() + "\u3000"), *line.words]
            joined = Paragraph("".join(w.text + (w.separator or "") for w in words).strip(), words, _merge_bounding_boxes([name.box, line.box]), False, line.block)
            result = [joined if p is line else p for p in result if p is not name]
            break
    return result


def _stands_beside_others(line, parts, lines, letter) -> bool:
    left, _, right, _ = _edges(line.box)
    row = 0
    for other in lines:
        if other is line or other.is_vertical or not 0.6 < other.box.height / line.box.height < 1.6:
            continue
        x0, _, x1, _ = _edges(other.box)
        away = abs(other.box.center_y - line.box.center_y)
        if away < 0.35 * line.box.height:
            row += x0 - right > LABEL_GAP * letter or left - x1 > LABEL_GAP * letter
        elif away < 1.9 * line.box.height and abs(x0 - left) > 0.6 * letter and abs(other.box.center_x - line.box.center_x) > 0.6 * letter:
            for part in parts:
                a, b = _edges(part[0].box)[0], _edges(part[-1].box)[2]
                if x0 > a - 0.5 * letter and x1 < b + 0.5 * letter and abs((a + b) / 2 - other.box.center_x) < 0.6 * letter:
                    return True
    return row >= 2 and max(map(len, parts)) <= 12 and not re.search(r"[、。，,!?！？]", line.full_text)


def _is_wrapped_end(a: Paragraph, b: Paragraph) -> bool:
    """The last letter or two of a centered label that was too long for one line, such as the \u5b9a of \u65b0\u3057\u3044\u30ec\u30fc\u30b9\u3092\u8a2d\u5b9a."""
    letter = _letter_width(a)
    return config.translate_enabled and bool(re.fullmatch(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]{1,2}", b.full_text.strip())) and \
        len(a.words) >= 6 and abs(a.box.center_x - b.box.center_x) < 0.6 * letter and \
        0.8 < b.box.height / a.box.height < 1.25 and b.box.center_y - a.box.center_y < 1.6 * a.box.height


# A line that ends or begins like this is in the middle of a sentence. A label isn't
GOES_ON = re.compile(r"([をにがはもとでてへの、,・（(「『]|(\S+\s.*|\S{4,})[을를은는에고며],?)$")  # 무기고 (armory) is a whole word
WENT_ON = re.compile(r"^[、。,.!?！？ぁぃぅぇぉっゃゅょァィゥェォッャュョーん々をがはにの）)」』]")


def _is_rest(text: str) -> bool:
    """The last one or two characters of a sentence that didn't fit into the line above, such as 요! or す。"""
    return config.translate_enabled and bool(re.fullmatch(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]{1,2}[.!?。！？]", text.strip()))


def _are_separate_labels(a: Paragraph, b: Paragraph, long_blocks=()) -> bool:
    """Whether two horizontal lines are labels of their own, such as a title and the time that is left. Only for engines that say
    which lines belong together. They are right nine times out of ten, so what else is known about the lines counts too."""
    if a.block is None or b.block is None:
        return False
    if a.box.center_y > b.box.center_y:
        a, b = b, a
    if _is_wrapped_end(a, b):
        return False
    count = [len(re.sub(r"[\W_]", "", p.full_text)) for p in (a, b)]
    if _is_rest(b.full_text) and count[0] >= 7 and not re.search(r"[。.!?！？…]$", a.full_text.strip()) and \
            abs((a.box.center_x - a.box.width / 2) - (b.box.center_x - b.box.width / 2)) < 0.5 * a.box.width / count[0]:
        return False  # so few characters don't tell how large they are
    heights, widths = (a.box.height, b.box.height), (_letter_width(a), _letter_width(b))
    taller = max(heights) / max(min(heights), 1e-9)
    wider = max(widths) / min(widths) if min(widths) > 0 else taller
    goes_on = a.block == b.block and a.block in long_blocks or bool(GOES_ON.search(a.full_text.strip()) or WENT_ON.match(b.full_text.strip()) or
                                                                          re.search(r"[、。，,](?!\d)", a.full_text + b.full_text))
    short = max(count) < 10 and not goes_on
    if min(taller, wider) > (1.08 if short else 1.15) and (heights[0] > heights[1]) == (widths[0] > widths[1] if min(widths) > 0 else heights[0] > heights[1]):
        return True  # another size is another text
    if short and max(taller, wider) > 1.05 and bool(re.search(r"\d", a.full_text)) != bool(re.search(r"\d", b.full_text)):
        return True  # the time that is left, a price or a level below a name
    letter = max(max(widths), 1e-9)
    ends = (b.box.center_x + b.box.width / 2) - (a.box.center_x + a.box.width / 2)
    ends_early = ends > 1.5 * letter
    same_edge = abs((a.box.center_x - a.box.width / 2) - (b.box.center_x - b.box.width / 2)) < 0.6 * letter
    open_end = not re.search(r"[、。,.!?！？…」』)）]$", a.full_text.strip())
    if a.block == b.block:  # there was still room for the next word, so the line didn't end because it was full
        return count[0] < 8 and not goes_on and ends_early and same_edge and open_end
    if goes_on:
        return False
    # In different blocks they only belong together if the upper line looks full
    full = same_edge and abs(ends) < 1.5 * letter  # both end where the space ends
    return count[0] < (7 if full else 9) or wider > 1.1 or ends_early and same_edge and open_end


def _are_lines_adjacent(line1: Paragraph, line2: Paragraph, long_blocks=()) -> bool:
    """
    Determines if two lines are close enough to be considered part of the same paragraph.
    This uses heuristics to be tolerant of small OCR inaccuracies.
    """
    b1, b2 = line1.box, line2.box
    is_vertical = line1.is_vertical

    if is_vertical:
        # For vertical text (read R->L), lines should have significant y-overlap
        # and be close on the x-axis.
        y_overlap = max(0,
                        min(b1.center_y + b1.height / 2, b2.center_y + b2.height / 2) - max(b1.center_y - b1.height / 2,
                                                                                            b2.center_y - b2.height / 2))
        has_enough_overlap = y_overlap > (min(b1.height, b2.height) * 0.5)

        # Check horizontal distance between line centers. Allow up to 1.9x the width of a line for spacing.
        horizontal_distance_ok = abs(b1.center_x - b2.center_x) < 1.9 * max(b1.width, b2.width)
        return has_enough_overlap and horizontal_distance_ok
    else:
        # For horizontal text (read T->B), lines should have significant x-overlap
        # and be close on the y-axis.
        x_overlap = max(0, min(b1.center_x + b1.width / 2, b2.center_x + b2.width / 2) - max(b1.center_x - b1.width / 2,
                                                                                             b2.center_x - b2.width / 2))
        has_enough_overlap = x_overlap > (min(b1.width, b2.width) * 0.5)

        # Check vertical distance. Allow up to 1.9x the height for line spacing.
        vertical_distance_ok = abs(b1.center_y - b2.center_y) < 1.9 * max(b1.height, b2.height)
        return has_enough_overlap and vertical_distance_ok and not _is_heading(line1, line2) and \
            not _are_separate_labels(line1, line2, long_blocks)


def _merge_lines_into_paragraph(lines: List[Paragraph]) -> Paragraph:
    """Merges a list of single-line Paragraphs into one cohesive Paragraph."""
    if not lines:
        return None

    is_vertical = lines[0].is_vertical

    if is_vertical:
        # Vertical text is read right-to-left
        lines.sort(key=lambda p: p.box.center_x, reverse=True)
    else:
        # Horizontal text is read top-to-bottom
        lines.sort(key=lambda p: p.box.center_y)

    all_words: List[Word] = []
    full_text_parts: List[str] = []
    all_boxes: List[BoundingBox] = []

    for line in lines:
        if all_words and (is_korean(full_text_parts[-1]) or is_korean(line.full_text)) and not _is_rest(line.full_text):
            # The space belongs to the word too: HitScanner counts the letters of the words
            last = all_words[-1]
            all_words[-1] = replace(last, text=last.text + ' ')
            full_text_parts[-1] += ' '
        all_words.extend(line.words)
        full_text_parts.append(line.full_text)
        all_boxes.append(line.box)

    full_text = "".join(full_text_parts)
    merged_box = _merge_bounding_boxes(all_boxes)

    return Paragraph(
        full_text=full_text,
        words=all_words,
        box=merged_box,
        is_vertical=is_vertical
    )


# NEW FUNCTION TO DETECT FURIGANA
def _classify_lines_by_size(
        lines: List[Paragraph]
) -> Tuple[List[Paragraph], List[Paragraph]]:
    """
    Separates lines into main text and furigana based on their size.

    Furigana is much smaller than the main text. This function calculates the
    median size (width for vertical, height for horizontal) and classifies
    any significantly smaller lines as furigana.

    Returns:
        A tuple containing two lists: (main_lines, furigana_lines).
    """
    main_lines: List[Paragraph] = []
    furigana_lines: List[Paragraph] = []

    vertical_lines = [p for p in lines if p.is_vertical]
    horizontal_lines = [p for p in lines if not p.is_vertical]

    if vertical_lines:
        # For vertical text, furigana lines are much thinner (smaller width)
        widths = [p.box.width for p in vertical_lines]
        if len(widths) > 1:
            median_width = statistics.median(widths)
            threshold = median_width * FURIGANA_VERTICAL_WIDTH_THRESHOLD
            for line in vertical_lines:
                if line.box.width < threshold:
                    furigana_lines.append(line)
                else:
                    main_lines.append(line)
        else:
            # If there's only one line, it's main text by definition
            main_lines.extend(vertical_lines)

    if horizontal_lines:
        # For horizontal text, furigana lines are much shorter (smaller height)
        heights = [p.box.height for p in horizontal_lines]
        if len(heights) > 1:
            median_height = statistics.median(heights)
            threshold = median_height * FURIGANA_HORIZONTAL_HEIGHT_THRESHOLD
            for line in horizontal_lines:
                if line.box.height < threshold:
                    furigana_lines.append(line)
                else:
                    main_lines.append(line)
        else:
            main_lines.extend(horizontal_lines)

    return main_lines, furigana_lines


def group_lines_into_paragraphs(lines: List[Paragraph]) -> List[Paragraph]:
    """
    Takes a flat list of single-line Paragraphs and groups them into
    multi-line Paragraphs based on proximity and orientation.

    This version includes a preprocessing step to identify and separate
    furigana, which is then excluded from the main paragraph grouping logic.
    """
    if not lines:
        return []

    # Classify lines into main text and furigana
    main_lines, furigana_lines = _classify_lines_by_size(lines)
    logger.debug(f"Identified and separated {len(furigana_lines)} furigana lines.")

    # Separate main lines by orientation for processing
    vertical_lines = [p for p in main_lines if p.is_vertical]
    horizontal_lines = [p for p in main_lines if not p.is_vertical]

    processed_paragraphs = []
    # Three or more lines that the engine kept together are a wrapped sentence, not labels
    per_block = Counter(p.block for p in lines if p.block is not None)
    long_blocks = {block for block, count in per_block.items() if count >= 3}

    for line_set in [vertical_lines, horizontal_lines]:
        while line_set:
            current_group = [line_set.pop(0)]
            i = 0
            while i < len(line_set):
                line_to_check = line_set[i]
                is_adjacent_to_group = any(
                    _are_lines_adjacent(grouped_line, line_to_check, long_blocks) for grouped_line in current_group)

                if is_adjacent_to_group:
                    current_group.append(line_set.pop(i))
                    # Restart check from the beginning since the group has grown
                    i = 0
                else:
                    i += 1

            merged_para = _merge_lines_into_paragraph(current_group)
            if merged_para:
                processed_paragraphs.append(merged_para)

    # Add the isolated furigana lines back as their own separate paragraphs
    final_paragraphs = processed_paragraphs + furigana_lines

    logger.debug(f"Regrouped {len(lines)} raw OCR lines into {len(final_paragraphs)} paragraphs.")
    return final_paragraphs
