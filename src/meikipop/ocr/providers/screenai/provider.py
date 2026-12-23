import ctypes
import logging
import os
import platform
import shutil
import sys
import time
import zipfile
from contextlib import contextmanager
from pathlib import Path
from typing import List, Optional

from PIL import Image
from .chrome_screen_ai_pb2 import VisualAnnotation

from meikipop.config.config import config
from meikipop.ocr.interface import OcrProvider, Paragraph, Word, BoundingBox
from meikipop.ocr.providers.postprocessing import group_lines_into_paragraphs, is_korean, is_wanted
from meikipop.utils.download import download_file
from meikipop.utils.paths import paths


logger = logging.getLogger(__name__)

# Google's own packages, pinned to one tested version so an update can't break Moji. The id is the
# SHA-256 in another spelling, so update both together:
# https://chrome-infra-packages.appspot.com/p/chromium/third_party/screen-ai
VERSION = "153.12"
PACKAGE_URL = "https://chrome-infra-packages.appspot.com/dl/chromium/third_party/screen-ai/{name}/+/{id}"
PACKAGES = {
    "windows-amd64": ("z4sS9xI0pT7nbNcKbnhPlcI5ykOCHJ_-DXZtx4STrkUC",
                      "cf8b12f71234a53ee76cd70a6e784f95c239ca43821c9ffe0d766dc78493ae45"),
    "linux": ("A4PwvEykxpY9h2XIOJMwZ8DDXd0fbE6gUUdd0a5wOKEC",
              "0383f0bc4ca4c6963d8765c838933067c0c35ddd1f6c4ea051475dd1ae7038a1"),
    "mac-arm64": ("c1KJeXOTsbZhqcUKnNU4GbTqloYVAbalVYQpaawr_6UC",
                  "735289797393b1b661a9c50a9cd53819b4ea96861501b6a555842969ac2bffa5"),
    "mac-amd64": ("Dc6BIsdUtf1NEzAXQRnv3VyWv3DIRRht20XF1gVLOq4C",
                  "0dce8122c754b5fd4d1330174119efdd5c96bf70c845186ddb45c5d6054b3aae"),
}
FREE_SPACE_NEEDED = 400 * 1024 ** 2
LIBRARY = 'chrome_screen_ai.dll' if sys.platform == 'win32' else 'libchromescreenai.so'
MANUAL_DIR = Path.home() / ".config" / "screen_ai"  # where people installed it by hand
DOWNLOAD_DIR = Path(paths.data_dir) / "screen_ai"


def package_name():
    """Which of Google's packages fits this computer, or None."""
    machine = platform.machine().lower()
    if sys.platform == "win32":
        return "windows-amd64" if sys.maxsize > 2 ** 32 else None
    if sys.platform == "darwin":
        return "mac-arm64" if machine == "arm64" else "mac-amd64"
    return "linux" if machine in ("x86_64", "amd64") else None


def find_resources():
    """The folder with the library: a copy installed by hand wins over the downloaded one."""
    for base in (MANUAL_DIR, DOWNLOAD_DIR / VERSION):
        if (base / "resources" / LIBRARY).exists():
            return base / "resources"
    return None


@contextmanager
def suppress_output():
    """Redirects C/C++ level stdout and stderr to devnull to suppress native library spam."""
    devnull = os.open(os.devnull, os.O_WRONLY)
    original_stdout = os.dup(1)
    original_stderr = os.dup(2)
    os.dup2(devnull, 1)
    os.dup2(devnull, 2)
    try:
        yield
    finally:
        os.dup2(original_stdout, 1)
        os.dup2(original_stderr, 2)
        os.close(original_stdout)
        os.close(original_stderr)
        os.close(devnull)



def _to_box(r, img_w, img_h) -> BoundingBox:
    x, y, width, height = r.x, r.y, r.width, r.height
    # Very short text sometimes comes with a box that is turned around its corner by 90 degrees. Translations are
    # drawn exactly on the text, so they need the real place. Lookup mode works with the boxes as they always were.
    angle = getattr(r, "angle", 0) or 0
    if config.translate_enabled and 45 < abs(angle) < 135:
        x, y = (r.x, r.y - r.width) if angle < 0 else (r.x - r.height, r.y)
        width, height = r.height, r.width
    return BoundingBox(center_x=(x + width / 2) / img_w, center_y=(y + height / 2) / img_h,
                       width=width / img_w, height=height / img_h)


class ScreenAiOcr(OcrProvider):
    NAME = "Chrome Screen AI (local)"
    runs_locally = True
    reads_korean = True

    # Class-level variables to ensure the native DLL is only initialized ONCE per app lifetime
    _is_initialized = False
    _lib = None
    _SkBitmap = None
    _cb1 = None
    _cb2 = None

    @classmethod
    def prepare(cls, progress, cancel):
        """Download Screen AI from Google, unless it's already here."""
        if find_resources():
            return
        name = package_name()
        if not name:
            raise RuntimeError("Google has no Screen AI version for this computer")
        DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(DOWNLOAD_DIR).free < FREE_SPACE_NEEDED:
            raise RuntimeError("it needs about 400 MB of free disk space")
        package_id, sha256 = PACKAGES[name]
        archive = DOWNLOAD_DIR / f"{name}-{VERSION}.zip"
        progress(0)
        download_file(PACKAGE_URL.format(name=name, id=package_id), sha256, str(archive), progress, cancel)

        # Unpack next to the final folder and rename at the end, so a half-unpacked copy is never used
        final = DOWNLOAD_DIR / VERSION
        tmp = DOWNLOAD_DIR / f"{VERSION}.tmp"
        shutil.rmtree(tmp, ignore_errors=True)
        with zipfile.ZipFile(archive) as z:
            z.extractall(tmp)
        shutil.rmtree(final, ignore_errors=True)
        os.replace(tmp, final)
        archive.unlink()
        logger.info(f"Screen AI {VERSION} installed in {final}")

    def __init__(self):
        self.model_dir = find_resources()
        if not self.model_dir:
            raise RuntimeError("Screen AI components missing.")
        self.dll_path = self.model_dir / LIBRARY
        self._initialize_library()

    def _initialize_library(self):
        # If already initialized by a previous instance, reuse the loaded lib and exit
        if ScreenAiOcr._is_initialized:
            self.lib = ScreenAiOcr._lib
            self.SkBitmap = ScreenAiOcr._SkBitmap
            return

        class SkColorInfo(ctypes.Structure):
            _fields_ = [('fColorSpace', ctypes.c_void_p), ('fColorType', ctypes.c_int32),
                        ('fAlphaType', ctypes.c_int32)]

        class SkISize(ctypes.Structure):
            _fields_ = [('fWidth', ctypes.c_int32), ('fHeight', ctypes.c_int32)]

        class SkImageInfo(ctypes.Structure):
            _fields_ = [('fColorInfo', SkColorInfo), ('fDimensions', SkISize)]

        class SkPixmap(ctypes.Structure):
            _fields_ = [('fPixels', ctypes.c_void_p), ('fRowBytes', ctypes.c_size_t), ('fInfo', SkImageInfo)]

        class SkBitmap(ctypes.Structure):
            _fields_ = [('fPixelRef', ctypes.c_void_p), ('fPixmap', SkPixmap), ('fFlags', ctypes.c_uint32)]

        self.SkBitmap = SkBitmap
        # linux fails to load lib without RTLD_LAZY
        if hasattr(os, 'RTLD_LAZY'):
            self.lib = ctypes.CDLL(str(self.dll_path), mode=os.RTLD_LAZY)
        else:
            self.lib = ctypes.CDLL(str(self.dll_path))

        @ctypes.CFUNCTYPE(ctypes.c_uint32, ctypes.c_char_p)
        def get_file_content_size(p):
            path = self.model_dir / p.decode('utf-8')
            return os.path.getsize(path) if path.exists() else 0

        @ctypes.CFUNCTYPE(None, ctypes.c_char_p, ctypes.c_uint32, ctypes.c_void_p)
        def get_file_content(p, s, ptr):
            path = self.model_dir / p.decode('utf-8')
            if path.exists():
                with open(path, 'rb') as f:
                    ctypes.memmove(ptr, f.read(s), s)

        # Store callbacks at the class level so Python's Garbage Collector doesn't delete them
        ScreenAiOcr._cb1 = get_file_content_size
        ScreenAiOcr._cb2 = get_file_content

        self.lib.SetFileContentFunctions.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        self.lib.InitOCRUsingCallback.restype = ctypes.c_bool
        self.lib.SetOCRLightMode.argtypes = [ctypes.c_bool]
        self.lib.PerformOCR.argtypes = [ctypes.POINTER(SkBitmap), ctypes.POINTER(ctypes.c_uint32)]
        self.lib.PerformOCR.restype = ctypes.c_void_p
        self.lib.FreeLibraryAllocatedCharArray.argtypes = [ctypes.c_void_p]

        # Suppress the initialization logs
        with suppress_output():
            self.lib.SetFileContentFunctions(ScreenAiOcr._cb1, ScreenAiOcr._cb2)
            if not self.lib.InitOCRUsingCallback():
                raise RuntimeError("InitOCRUsingCallback failed.")
            self.lib.SetOCRLightMode(False)
            time.sleep(0.5)

        # Mark as globally initialized
        ScreenAiOcr._lib = self.lib
        ScreenAiOcr._SkBitmap = self.SkBitmap
        ScreenAiOcr._is_initialized = True

    def scan(self, image: Image.Image) -> Optional[List[Paragraph]]:
        try:
            if image.width * image.height > 4000000:
                image.thumbnail((2000, 2000), Image.Resampling.LANCZOS)

            img_rgba = image.convert('RGBA')
            width, height = img_rgba.size
            img_bytes = img_rgba.tobytes()

            bitmap = self.SkBitmap()
            bitmap.fPixmap.fPixels = ctypes.cast(ctypes.c_char_p(img_bytes), ctypes.c_void_p)
            bitmap.fPixmap.fRowBytes = width * 4
            bitmap.fPixmap.fInfo.fColorInfo.fColorType = 4  # kRGBA_8888
            bitmap.fPixmap.fInfo.fColorInfo.fAlphaType = 1  # kPremul
            bitmap.fPixmap.fInfo.fDimensions.fWidth = width
            bitmap.fPixmap.fInfo.fDimensions.fHeight = height

            output_length = ctypes.c_uint32(0)

            # Suppress the heavy console spam during the actual OCR process
            with suppress_output():
                result_ptr = self.lib.PerformOCR(ctypes.byref(bitmap), ctypes.byref(output_length))

            if not result_ptr:
                return []

            proto_bytes = ctypes.string_at(result_ptr, output_length.value)
            self.lib.FreeLibraryAllocatedCharArray(result_ptr)

            response = VisualAnnotation()
            response.ParseFromString(proto_bytes)

            return self._transform(response, width, height)

        except Exception as e:
            logger.error(f"{self.NAME} error: {e}", exc_info=True)
            return None

    def _transform(self, response: VisualAnnotation, img_w: int, img_h: int) -> List[Paragraph]:
        raw_lines = []
        for line_box in response.lines:
            line_text = ''.join(w.utf8_string for w in line_box.words)
            if not is_wanted(line_text):
                continue
            with_spaces = is_korean(line_text)
            line_bbox = _to_box(line_box.bounding_box, img_w, img_h)

            is_vertical = (line_box.direction == 3)  # DIRECTION_TOP_TO_BOTTOM

            words_in_line = []
            full_line_text = ""
            for i, word_box in enumerate(line_box.words, start=1):
                space = with_spaces and word_box.has_space_after and i < len(line_box.words)
                for n, symbol in enumerate(word_box.symbols, start=1):
                    # The space belongs to the word's last letter, so the words still add up to the full text
                    text = symbol.utf8_string + (' ' if space and n == len(word_box.symbols) else '')
                    w_bbox = _to_box(symbol.bounding_box, img_w, img_h)
                    words_in_line.append(Word(
                        text=text,
                        separator='',
                        box=w_bbox
                    ))
                    full_line_text += text

            raw_lines.append(Paragraph(
                full_text=full_line_text,
                words=words_in_line,
                box=line_bbox,
                is_vertical=is_vertical
            ))

        return group_lines_into_paragraphs(raw_lines)
