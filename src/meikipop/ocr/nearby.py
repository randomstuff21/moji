# meikipop/ocr/nearby.py
import logging
from typing import List, Optional

from PIL import Image

from meikipop.ocr.interface import BoundingBox, OcrProvider, Paragraph, Word
from meikipop.utils.logger import CONSOLE_ONLY

logger = logging.getLogger(__name__)

NEARBY_WIDTH, NEARBY_HEIGHT = 800, 500  # pixels of the closer look around the mouse
EDGE = 3  # pixels; text this close to the edge of the closer look is probably cut off


class ScreenText:
    """The text of one screenshot. OCR engines tend to miss a character standing alone on a big
    screen, but find it when they only get the area around it, so look_closer() can add to it."""

    def __init__(self, paragraphs: Optional[List[Paragraph]], image: Image.Image, backend: OcrProvider, lock):
        self.paragraphs = list(paragraphs or [])
        self._image = image
        self._backend = backend
        self._lock = lock
        self._looked_at = []  # areas that don't need another look

    def look_closer(self, x: float, y: float) -> bool:
        """Scan the area around a point (0 to 1) once more. Returns whether it found any text."""
        # Never for online engines: it would send them more pictures of the screen.
        if not getattr(self._backend, "runs_locally", False) or not (0 <= x <= 1 and 0 <= y <= 1):
            return False
        img_w, img_h = self._image.size
        width, height = min(NEARBY_WIDTH, img_w), min(NEARBY_HEIGHT, img_h)
        if (width, height) == (img_w, img_h):
            return False  # the first scan was already this small
        px, py = x * img_w, y * img_h
        if any(l <= px <= r and t <= py <= b for l, t, r, b in self._looked_at):
            return False

        left = int(max(0, min(px - width / 2, img_w - width)))
        top = int(max(0, min(py - height / 2, img_h - height)))
        with self._lock:
            found = self._backend.scan(self._image.crop((left, top, left + width, top + height)))
        # the middle of this area is done; nearer the edge, a look centered there may find more
        self._looked_at.append((px - width / 4, py - height / 4, px + width / 4, py + height / 4))

        def to_screen(box):
            return BoundingBox((left + box.center_x * width) / img_w, (top + box.center_y * height) / img_h,
                               box.width * width / img_w, box.height * height / img_h)

        added = []
        for p in found or []:
            box = to_screen(p.box)
            under_mouse = abs(x - box.center_x) <= box.width / 2 and abs(y - box.center_y) <= box.height / 2
            if under_mouse or not self._is_cut_off(p.box, width, height):
                words = [Word(w.text, w.separator, to_screen(w.box) if w.box else None) for w in p.words]
                added.append(Paragraph(p.full_text, words, box, p.is_vertical))
        # At the end, so text from the full scan always wins
        self.paragraphs += added
        logger.info(f"Closer look around the mouse found {len(added)} paragraphs.", extra=CONSOLE_ONLY)
        return bool(added)

    @staticmethod
    def _is_cut_off(box, width, height):
        return (box.center_x - box.width / 2 < EDGE / width or box.center_x + box.width / 2 > 1 - EDGE / width or
                box.center_y - box.height / 2 < EDGE / height or box.center_y + box.height / 2 > 1 - EDGE / height)
