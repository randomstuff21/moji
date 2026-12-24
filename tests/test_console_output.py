import tests  # first: a temporary settings folder, and hands off the mouse

import ctypes
import os
import subprocess
import sys
import unittest
from unittest import mock

from meikipop.ocr.providers.screenai import provider

# Moji prints while an OCR library's own messages are muted, as happens at every start.
SCRIPT = """
import logging
from meikipop.utils.logger import setup_logging
from meikipop.ocr.providers.screenai.provider import suppress_output
setup_logging()
with suppress_output():
    print("printed while muted")
    logging.getLogger("test").info("logged while muted \\u639b\\u3051\\u308b")
    import os
    os.write(1, b"library chatter")
print("printed afterwards")
"""


class TestConsoleOutput(unittest.TestCase):
    def test_only_the_library_is_muted(self):
        result = subprocess.run([sys.executable, "-c", SCRIPT], capture_output=True, timeout=60,
                                env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        output = result.stdout.decode("utf-8")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("printed while muted", output)
        self.assertIn("logged while muted 掛ける", output)
        self.assertIn("printed afterwards", output)
        self.assertNotIn("library chatter", output)

    @unittest.skipUnless(sys.platform == "win32", "only Windows consoles raise an error here")
    def test_printing_while_muted_does_not_crash_in_a_real_console(self):
        # CREATE_NO_WINDOW still gives the process a real console, just an invisible one.
        # The standard handles must not be redirected, or it would not be a console any more.
        result = subprocess.run([sys.executable, "-c", SCRIPT], timeout=60,
                                creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual(result.returncode, 0)

    @unittest.skipUnless(sys.platform == "win32", "only on Windows does the library have outputs of its own")
    def test_the_library_gets_an_output_that_stays_open(self):
        """Screen AI keeps the outputs that it finds while it loads. Moji's own must be back afterwards."""
        kernel = ctypes.WinDLL("kernel32")
        kernel.GetStdHandle.restype = kernel.SetStdHandle.restype = ctypes.c_void_p

        def outputs():
            return [kernel.GetStdHandle(n) for n in (-11, -12)]
        before = outputs()
        with provider.muted_library():
            muted = outputs()
        with self.assertRaises(RuntimeError), provider.muted_library():
            self.assertEqual(outputs(), muted)  # the same one each time
            raise RuntimeError("the library could not be loaded")
        self.assertEqual(outputs(), before)
        self.assertEqual(len(set(muted)), 1)
        self.assertNotIn(muted[0], before)
        self.assertFalse(provider._nowhere.closed)
        with mock.patch.object(os, "dup2") as redirect, provider.muted_call():
            pass
        redirect.assert_not_called()  # other threads can print while the library reads


if __name__ == "__main__":
    unittest.main()
