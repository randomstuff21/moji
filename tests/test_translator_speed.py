import tests  # first: a temporary settings folder, and hands off the mouse

import subprocess
import sys
import unittest

from meikipop.utils import full_speed


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class TestAnotherProgram(unittest.TestCase):
    def test_windows_agrees_for_a_program_that_moji_started(self):
        other = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            self.assertTrue(full_speed.ask(process=int(other._handle)))
            self.assertFalse(full_speed.ask(process=0x7FFFFFF0))  # so it really was asked for that one
        finally:
            other.kill()
            other.communicate()


if __name__ == "__main__":
    unittest.main()
