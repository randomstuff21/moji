import faulthandler
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from meikipop.config.config import config
from meikipop.utils.logger import LogFile, hide_private

# What the windowed exe does: no console, then normal logging.
SCRIPT = """
import sys
{setup}
from meikipop.utils.logger import CONSOLE_ONLY, setup_logging, start_log_file
start_log_file()
import logging, threading
setup_logging()
log = logging.getLogger("test")
log.info("engine loaded")
log.info("Looking up: secret", extra=CONSOLE_ONLY)
def fail(): raise ValueError("thread broke")
t = threading.Thread(target=fail); t.start(); t.join()
raise RuntimeError("app broke")
"""


class TestLogFile(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = os.path.join(folder.name, "moji.log")
        self.folder = folder.name

    def read(self, name="moji.log"):
        with open(os.path.join(self.folder, name), encoding="utf-8") as f:
            return f.read()

    def test_starts_over_at_the_size_limit(self):
        log = LogFile(self.path, max_bytes=100)
        self.addCleanup(faulthandler.disable)
        log.write("a" * 101 + "\n")
        log.write("new\n")
        log.close()
        self.assertEqual(self.read(), "new\n")
        self.assertIn("aaa", self.read("moji.old.log"))

    def test_api_keys_and_translated_text_are_hidden(self):
        with mock.patch.object(config, "deepl_api_key", "my-deepl-key"):
            self.assertEqual(hide_private("bad my-deepl-key"), "bad [hidden]")
        for message in ("503 for url: https://translate.googleapis.com/translate_a/single?client=x&q=%E9%A3%9F",
                        "Max retries exceeded with url: /language/translate/v2?key=abc (Caused by x)"):
            hidden = hide_private(message)
            self.assertIn("?[hidden]", hidden)
            self.assertNotIn("abc", hidden)
            self.assertNotIn("%E9", hidden)
        self.assertEqual(hide_private("Is it running? Yes"), "Is it running? Yes")

    def run_and_read_log(self, setup):
        subprocess.run([sys.executable, "-c", SCRIPT.replace("{setup}", setup)], timeout=60,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       env={**os.environ, "WIN_PD_OVERRIDE_LOCAL_APPDATA": self.folder})
        text = self.read(os.path.join("meikipop", "moji.log"))
        for expected in ("engine loaded", "thread broke", "app broke", "Traceback"):
            self.assertIn(expected, text)
        self.assertNotIn("secret", text)

    @unittest.skipUnless(sys.platform == "win32", "the data folder override is for Windows")
    def test_without_a_console_errors_are_saved(self):
        self.run_and_read_log("sys.stdout = sys.stderr = None")

    @unittest.skipUnless(sys.platform == "win32", "the data folder override is for Windows")
    def test_the_exe_logs_even_when_started_by_another_program(self):
        self.run_and_read_log("sys.frozen = True")


if __name__ == "__main__":
    unittest.main()
