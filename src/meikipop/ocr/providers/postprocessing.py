# meikipop/ocr/providers/postprocessing.py
import logging
import re
import statistics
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
                words = [*row.words[:-1], Word(last.text + ' ', last.separator, last.box), *part.words]
                joined[i] = Paragraph(f"{row.full_text} {part.full_text}", words, _merge_bounding_boxes([a, b]), False)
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


def _are_lines_adjacent(line1: Paragraph, line2: Paragraph) -> bool:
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
        return has_enough_overlap and vertical_distance_ok and not _is_heading(line1, line2)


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
        if all_words and (is_korean(full_text_parts[-1]) or is_korean(line.full_text)):
            # The space belongs to the word too: HitScanner counts the letters of the words
            last = all_words[-1]
            all_words[-1] = Word(last.text + ' ', last.separator, last.box)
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

    for line_set in [vertical_lines, horizontal_lines]:
        while line_set:
            current_group = [line_set.pop(0)]
            i = 0
            while i < len(line_set):
                line_to_check = line_set[i]
                is_adjacent_to_group = any(
                    _are_lines_adjacent(grouped_line, line_to_check) for grouped_line in current_group)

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
