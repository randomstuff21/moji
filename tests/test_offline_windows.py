"""Unpacks, starts and stops a pretend translator the way Moji does on Windows. Nothing comes from the internet."""
import tests  # first: a temporary settings folder, and hands off the mouse

import hashlib
import io
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from meikipop.config.config import config
from meikipop.translate import offline, offline_check
from tests.test_offline import FAKE_ENGINE

MODEL = b"pretend model"

# Another program that starts the translator and then crashes without closing it
CRASHING_MOJI = '''
import os, sys, time
from meikipop.config.config import config
from meikipop.translate import offline
config.offline_download = "yes"
offline.BASE_DIR, offline.OLD_MODELS_DIR = sys.argv[1], sys.argv[2]
translator = offline.OfflineTranslator()
while message := translator.status():
    assert "Retrying" not in message, message
    time.sleep(0.05)
print(translator._url, flush=True)
os._exit(1)
'''


def pretend_engine_zip():
    """llama-server.exe made from pip's small launcher program, which runs the Python script attached to it."""
    from pip._vendor import distlib
    launcher = Path(distlib.__file__).with_name("t64.exe").read_bytes()
    script = io.BytesIO()
    with zipfile.ZipFile(script, "w") as z:
        z.writestr("__main__.py", FAKE_ENGINE.split("\n", 1)[1])
    engine = launcher + f'#!"{sys.executable}"\r\n'.encode() + script.getvalue()
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("some folder/llama-server.exe", engine)
        z.writestr("some folder/ggml.dll", "pretend library")
    return archive.getvalue()


@unittest.skipUnless(sys.platform == "win32", "tests the Windows version of the translator")
class TestOfflineOnWindows(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = pretend_engine_zip()

    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.base = os.path.join(folder.name, "offline translator")  # a space, as in many Windows user names
        self.files = {"/engine": self.engine, "/model": MODEL}
        self.requests = []
        test = self

        class Files(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                test.requests.append(self.path)
                self.send_response(200)
                self.send_header("Content-Length", str(len(test.files[self.path])))
                self.end_headers()
                self.wfile.write(test.files[self.path])

        server = ThreadingHTTPServer(("127.0.0.1", 0), Files)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        web = f"http://127.0.0.1:{server.server_port}"
        for patch in (
                mock.patch.object(config, "offline_download", "yes"),
                mock.patch.object(offline, "BASE_DIR", self.base),
                mock.patch.object(offline, "OLD_MODELS_DIR", os.path.join(folder.name, "old")),
                mock.patch.object(offline, "ENGINE_FILE", {"url": web + "/engine", "name": "engine.zip",
                                                           "sha256": hashlib.sha256(self.engine).hexdigest()}),
                mock.patch.object(config, "offline_quality", ""),
                mock.patch.dict(offline.MODELS, lightweight=replace(offline.MODELS["lightweight"], file={
                    "url": web + "/model", "name": offline.MODELS["lightweight"].file["name"],
                    "sha256": hashlib.sha256(MODEL).hexdigest()}))):
            patch.start()
            self.addCleanup(patch.stop)
        self.translator = offline.OfflineTranslator()
        self.addCleanup(self.translator.stop)

    def answers(self, url):
        try:
            self.translator._http.get(url + "/health", timeout=1)
            return True
        except offline.requests.RequestException:
            return False

    def assert_stops(self, url):
        end = time.time() + 10
        while self.answers(url) and time.time() < end:
            time.sleep(0.1)
        self.assertFalse(self.answers(url), "the translator is still running")

    def test_downloads_unpacks_starts_translates_and_stops(self):
        result = offline_check.check(self.translator)
        self.assertTrue(result["ok"], result)
        self.assertEqual([s["translation"] for s in result["sentences"]],
                         [f"EN {text}" for _, text in offline_check.SENTENCES])
        self.assertEqual(self.requests, ["/engine", "/model"])  # the second start downloads nothing
        engine = os.path.join(self.base, f"engine-{offline.ENGINE_TAG}", "some folder")
        self.assertEqual(sorted(os.listdir(engine)), ["ggml.dll", "llama-server.exe"])
        self.assertNotIn("engine.zip", os.listdir(self.base))

    def test_stop_ends_the_program(self):
        offline_check._start(self.translator)
        url = self.translator._url
        self.assertTrue(self.answers(url))
        self.translator.stop()
        self.assert_stops(url)

    def test_translator_closes_when_moji_crashes(self):
        self.translator._install()
        crashed = subprocess.run([sys.executable, "-c", CRASHING_MOJI, self.base, offline.OLD_MODELS_DIR],
                                 capture_output=True, text=True, timeout=60,
                                 env=dict(os.environ, MOJI_DATA_DIR=os.path.dirname(self.base)))
        url = crashed.stdout.strip()
        self.assertTrue(url.startswith("http://127.0.0.1:"), crashed.stderr)
        self.assert_stops(url)

    def test_damaged_engine_is_never_unpacked(self):
        self.files["/engine"] = self.engine[:-1] + b"?"
        self.assertIn("damaged", offline_check.check(self.translator)["error"])
        self.assertEqual(os.listdir(self.base), [])


if __name__ == "__main__":
    unittest.main()
