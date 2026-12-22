# meikipop/gui/dictionary_setup.py
"""Gets the dictionary at startup and explains what to do if the download doesn't work."""
import logging
import os

from meikipop.dictionary.customdict import download_dictionary
from meikipop.gui import dialogs
from meikipop.utils.download import DownloadDamaged

logger = logging.getLogger(__name__)

NEEDED = "Moji needs its dictionary (about 14 MB, once) to look up words."
DAMAGED = ("The downloaded file didn't pass Moji's safety check, so Moji deleted it without opening it. "
           "This can happen when a download gets damaged on the way.\n\n" + NEEDED)
NOT_SAVED = "The file couldn't be saved. Check that your disk isn't full.\n\n" + NEEDED
NO_CONNECTION = ("Check your internet connection. If it works, the download page may be down for a while.\n\n" + NEEDED)


def ensure_dictionary(file_path: str) -> bool:
    """True once a dictionary is there. One the user built or imported is never checked or replaced."""
    while not os.path.exists(file_path):
        logger.info("Dictionary file not found. Downloading it.")
        try:
            download_dictionary(file_path)
            continue
        except DownloadDamaged as e:
            error, text = e, DAMAGED
        except OSError as e:
            error, text = e, NOT_SAVED
        except Exception as e:
            error, text = e, NO_CONNECTION
        logger.error(f"Failed to download dictionary: {error}")
        if not dialogs.ask("The dictionary couldn't be downloaded", text, "Try Again", "Close Moji",
                           take_focus=False):
            return False
    return True
