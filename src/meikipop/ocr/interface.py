# meikipop/ocr/interface.py
import abc
from dataclasses import dataclass
from typing import List, Optional

from PIL import Image


@dataclass(frozen=True)
class BoundingBox:
    """A normalized bounding box. All coordinates are floats between 0.0 and 1.0."""
    center_x: float
    center_y: float
    width: float
    height: float


@dataclass(frozen=True)
class Word:
    """Represents a single word recognized by the OCR."""
    text: str  # this can be either a word or a single character
    separator: str  # The separator that follows the word (e.g., a space) - optional
    box: BoundingBox
    confidence: float = 1.0  # how sure the engine is, 0 to 1 - optional


@dataclass(frozen=True)
class Paragraph:
    """Represents a block of text, composed of words."""
    full_text: str
    words: List[Word]
    box: BoundingBox
    is_vertical: bool  # True if text is top-to-bottom - optional
    block: Optional[int] = None  # lines that the engine thinks belong together have the same number - optional


class OcrProvider(abc.ABC):
    """
    Abstract base class for an OCR provider.

    Any class that implements this interface can be used by the application's
    OcrProcessor. This allows for easily swapping out different OCR backends.
    """

    # Set to True only if screenshots never leave this computer. Moji may then scan the area around
    # the mouse a second time when the first scan found nothing there.
    runs_locally = False

    # False if the engine can't read Korean: translate mode then suggests another one. None if unknown.
    reads_korean: Optional[bool] = None

    @property
    @abc.abstractmethod
    def NAME(self) -> str:
        """A user-friendly name for this provider."""
        raise NotImplementedError

    @classmethod
    def prepare(cls, progress, cancel):
        """
        Optional: download whatever the provider needs before it is created. Runs on a background thread.

        Args:
            progress: Call with a whole number from 0 to 100 while downloading.
            cancel: A threading.Event. Stop when it is set (raise DownloadCancelled).
        """

    @abc.abstractmethod
    def scan(self, image: Image.Image) -> Optional[List[Paragraph]]:
        """
        Performs OCR on the given image.

        Args:
            image: A PIL Image object to perform OCR on.

        Returns:
            A list of Paragraph objects found in the image, or None if an
            error occurred. Returns an empty list if no text is found.
        """
        raise NotImplementedError
