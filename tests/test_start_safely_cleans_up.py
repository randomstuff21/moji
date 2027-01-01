"""A test that starts Moji has to delete its folder, with the 300 MB that an exe unpacks. They once added up to 34 GB."""
import tests  # first: a temporary settings folder, and hands off the mouse

import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tests import start_safely

ROOT = Path(__file__).parents[1]
# A pretend Moji: it unpacks something, and a helper of it keeps files open until it is ended
APP = """import os, subprocess, sys, tempfile, time
folder = tempfile.mkdtemp(prefix="_MEI")
hold = "import sys, time; f = [open(p, 'w') for p in sys.argv[1:]]; print('ready', flush=True); time.sleep(120)"
p = subprocess.Popen([sys.executable, "-c", hold, folder + "/a.dll", os.environ["MOJI_DATA_DIR"] + "/b.log"], stdout=subprocess.PIPE)
p.stdout.readline()
print(folder, "is running", flush=True)
time.sleep(120)
"""
TOOL = """import tests, sys, time
from tests.start_safely import Started
moji = Started([sys.executable, "-c", sys.argv[1]]).__enter__()
moji.wait_until_up()
print(moji.folder, flush=True)
time.sleep(120)
"""


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class TestCleansUp(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)  # only the folders of this test are looked at
        self.addCleanup(folder.cleanup)
        self.temp = folder.name
        for patch in (mock.patch.object(tempfile, "tempdir", self.temp), mock.patch.dict(os.environ, TEMP=self.temp, TMP=self.temp)):
            patch.start()
            self.addCleanup(patch.stop)

    def killed_tool(self):
        tool = subprocess.Popen([sys.executable, "-c", TOOL, APP], cwd=ROOT, stdout=subprocess.PIPE, text=True)
        self.addCleanup(tool.stdout.close)
        self.addCleanup(tool.wait)
        self.addCleanup(tool.kill)
        return tool, tool.stdout.readline().strip()

    def test_nothing_is_left(self):
        model = Path(self.temp, "model.gguf")
        model.write_text("the user's own")
        with start_safely.Started([sys.executable, "-c", APP], more=lambda folder: os.link(model, os.path.join(folder, "model.gguf"))) as moji:
            moji.wait_until_up()
            self.assertIn(os.path.join(moji.folder, "temp", "_MEI"), moji.read())  # it was unpacked inside
        self.assertEqual(os.listdir(self.temp), ["model.gguf"])
        self.assertEqual(model.read_text(), "the user's own")  # the folder only had a link to it

    def test_the_next_one_removes_what_a_killed_one_left(self):
        tool, folder = self.killed_tool()
        others = [os.path.join(self.temp, name) for name in ("moji-start-abc", "_MEI123", "something")]
        for other in others:
            os.mkdir(other)
        start_safely.remove_leftovers()
        self.assertTrue(os.path.exists(os.path.join(folder, "config.ini")))  # that test is still running
        tool.kill()
        tool.wait()
        end = time.monotonic() + 10
        while os.path.exists(folder) and time.monotonic() < end:
            start_safely.remove_leftovers()
            time.sleep(0.1)
        self.assertFalse(os.path.exists(folder))
        self.assertTrue(all(map(os.path.exists, others)))  # nobody knows whose they are


if __name__ == "__main__":
    unittest.main()
