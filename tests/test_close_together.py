"""Whatever a test program started has to end together with it. A forgotten one once held 4.5 GB for more than two hours."""
import tests  # first: a temporary settings folder, and hands off the mouse

import ctypes
import subprocess
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).parents[1]
# A test tool that starts a helper, which starts another one, and then ends in some way
TOOL = """import tests, subprocess, sys, time
inner = "import time; time.sleep(120)"
helper = "import subprocess, sys, time; p = subprocess.Popen([sys.executable, '-c', %r]); print(p.pid, flush=True); time.sleep(120)" % inner
p = subprocess.Popen([sys.executable, "-c", helper], stdout=subprocess.PIPE, text=True)
print(p.pid, p.stdout.readline().strip(), flush=True)
"""


def is_running(pid):
    kernel = ctypes.WinDLL("kernel32")
    kernel.OpenProcess.restype, kernel.OpenProcess.argtypes = ctypes.c_void_p, [ctypes.c_uint, ctypes.c_int, ctypes.c_uint]
    kernel.WaitForSingleObject.argtypes, kernel.CloseHandle.argtypes = [ctypes.c_void_p, ctypes.c_uint], [ctypes.c_void_p]
    handle = kernel.OpenProcess(0x100000, 0, pid)  # only to wait for it
    if not handle:
        return False
    running = kernel.WaitForSingleObject(handle, 0) == 0x102
    kernel.CloseHandle(handle)
    return running


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class TestNothingStaysOpen(unittest.TestCase):
    def start(self, end):
        tool = subprocess.Popen([sys.executable, "-c", TOOL + end], cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, text=True)
        self.addCleanup(tool.stdout.close)
        self.addCleanup(tool.stdin.close)
        self.addCleanup(tool.wait)
        self.addCleanup(tool.kill)
        pids = [int(p) for p in tool.stdout.readline().split()]
        self.assertEqual(len(pids), 2)
        return tool, pids

    def assert_all_gone(self, pids):
        end = time.monotonic() + 5
        while time.monotonic() < end and any(map(is_running, pids)):
            time.sleep(0.05)
        self.assertEqual([p for p in pids if is_running(p)], [])

    def test_when_it_finishes_and_its_result_stays_the_same(self):
        for code in (0, 3):
            tool, pids = self.start(f"sys.stdin.readline(); sys.exit({code})")
            self.assertTrue(all(map(is_running, pids)))  # so it really had something to close
            tool.stdin.write("\n")
            tool.stdin.flush()
            self.assertEqual(tool.wait(20), code)
            self.assert_all_gone(pids)

    def test_when_it_fails(self):
        tool, pids = self.start("raise RuntimeError")
        self.assertEqual(tool.wait(20), 1)
        self.assert_all_gone(pids)

    def test_when_it_is_stopped(self):
        tool, pids = self.start("time.sleep(120)")
        self.assertTrue(all(map(is_running, pids)))
        tool.kill()
        self.assert_all_gone(pids)


if __name__ == "__main__":
    unittest.main()
