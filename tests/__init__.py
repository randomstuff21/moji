"""Loaded by every test file before anything of Moji. It keeps tests away from the user's own PC setup:

- All of Moji's files (settings, dictionary, log, downloads) are in a temporary folder.
- Windows are not really shown, and code that moves or clicks the real mouse fails.
- Programs that a test starts end together with it, however it ends (close_together.py).

To start the whole app, use tests/start_safely.py."""
import atexit
import os
import shutil
import sys
import tempfile

if "meikipop.utils.paths" in sys.modules:
    raise RuntimeError("Put 'import tests' first: Moji has already opened the real settings folder.")

# The app of this folder, also in a second copy of the project that uses the same virtualenv
SOURCE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")
sys.path.insert(0, SOURCE)
os.environ["PYTHONPATH"] = SOURCE

from tests.close_together import end_with_me

end_with_me()

FOLDER = tempfile.mkdtemp(prefix="moji-tests-")
atexit.register(shutil.rmtree, FOLDER, ignore_errors=True)
os.environ["MOJI_DATA_DIR"] = FOLDER  # programs that a test starts get it too
os.environ["HF_HOME"] = os.path.join(FOLDER, "models")  # models that programs on this PC share
os.environ["QT_QPA_PLATFORM"] = "offscreen"


def _hands_off(*args, **kwargs):
    raise AssertionError("Tests must never move or click the real mouse. Use QTest on the widget instead.")


from PyQt6.QtGui import QCursor

QCursor.setPos = _hands_off
if sys.platform == "win32":
    import ctypes
    for _name in ("SetCursorPos", "mouse_event", "SendInput"):
        setattr(ctypes.windll.user32, _name, _hands_off)
