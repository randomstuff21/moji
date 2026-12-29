import tests  # first: a temporary settings folder, and hands off the mouse

import sys
import unittest

from meikipop.utils import full_speed


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class TestFullSpeed(unittest.TestCase):
    def test_windows_agrees_and_takes_it_back(self):
        self.assertTrue(full_speed.ask())
        self.assertTrue(full_speed.ask(False))

    def test_the_priority_of_a_thread(self):
        full_speed.this_thread_first()  # only must not fail


if __name__ == "__main__":
    unittest.main()
