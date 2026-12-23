"""Runs the offline translator end to end against a local file server and a stand-in engine."""
import tests  # first: a temporary settings folder, and hands off the mouse

import hashlib
import os
import stat
import sys
import tempfile
import threading
import time
import unittest
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from meikipop.config.config import config
from meikipop.translate import engines, offline

MODEL = os.urandom(3_000_000)
FAKE_ENGINE = '''#!%s
import json, os, sys, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
if os.environ.get("FAKE_NO_GPU") and "-ngl" not in sys.argv: sys.exit(1)
KEY, T0 = os.environ["LLAMA_API_KEY"], time.time()
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def out(self, code, obj):
        b = json.dumps(obj).encode(); self.send_response(code)
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self): self.out(200 if time.time() - T0 > 0.5 else 503, {})
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.headers.get("Authorization") != "Bearer " + KEY: return self.out(401, {})
        text = body["messages"][-1]["content"]
        text = text[text.index("<text>") + 6:-7] if "<text>" in text else text.split("\\n\\n", 1)[1]
        self.out(200, {"choices": [{"message": {"content": " EN " + text + "\\n"}}]})
ThreadingHTTPServer(("127.0.0.1", int(sys.argv[sys.argv.index("--port") + 1])), H).serve_forever()
''' % sys.executable


class Files(BaseHTTPRequestHandler):
    ranges = []

    def log_message(self, *a):
        pass

    def do_GET(self):
        rng = self.headers.get("Range")
        start = int(rng[6:-1]) if rng else 0
        Files.ranges.append(start)
        self.send_response(206 if rng else 200)
        self.send_header("Content-Length", str(len(MODEL) - start))
        self.end_headers()
        self.wfile.write(MODEL[start:])


@unittest.skipIf(sys.platform == "win32", "the stand-in engine is a Unix script")
class TestOffline(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.engine = os.path.join(self.dir, "llama-server")
        with open(self.engine, "w") as f:
            f.write(FAKE_ENGINE)
        os.chmod(self.engine, os.stat(self.engine).st_mode | stat.S_IEXEC)
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), Files)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = os.path.join(self.dir, "data")
        spec = {"url": f"http://127.0.0.1:{self.srv.server_port}/m", "name": "m.gguf",
                "sha256": hashlib.sha256(MODEL).hexdigest()}
        self.patches = [patch.object(config, "offline_download", "yes"), patch.object(offline, "BASE_DIR", self.base), patch.object(config, "offline_quality", "original"),
                        patch.dict(offline.MODELS, original=replace(offline.MODELS["original"], file=spec)),
                        patch.object(offline, "OLD_MODELS_DIR", os.path.join(self.dir, "old")),
                        patch.object(offline.OfflineTranslator, "_server_path", lambda s: self.engine)]
        for p in self.patches:
            p.start()
        Files.ranges = []
        self.t = offline.OfflineTranslator()

    def tearDown(self):
        self.t.stop()
        self.srv.shutdown()
        self.srv.server_close()
        for p in self.patches:
            p.stop()

    def wait_ready(self):
        end = time.time() + 20
        while time.time() < end:
            msg = self.t.status()
            if msg is None:
                return
            self.assertNotIn("Retrying", msg)
            time.sleep(0.05)
        self.fail("never became ready")

    def test_install_start_translate_stop(self):
        self.assertIsNotNone(self.t.status())
        self.wait_ready()
        texts = [f"ホーム{i}" for i in range(12)]
        self.assertEqual(self.t.translate_many(texts, "English"), [f"EN {x}" for x in texts])
        proc = self.t._proc
        self.t.stop()
        self.assertIsNotNone(proc.poll())
        self.wait_ready()  # starts again without downloading again
        self.assertEqual(Files.ranges, [0])

    def test_interrupted_download_resumes(self):
        os.makedirs(self.base)
        with open(os.path.join(self.base, "m.gguf.part"), "wb") as f:
            f.write(MODEL[:1_000_000])
        self.wait_ready()
        self.assertEqual(Files.ranges, [1_000_000])

    def test_damaged_download_is_rejected(self):
        offline.MODELS["original"].file["sha256"] = "0" * 64
        self.t.status()
        self.t._thread.join(20)
        self.assertIn("damaged", self.t.status())
        self.assertEqual(os.listdir(self.base), [])

    def test_falls_back_to_processor(self):
        with patch.dict(os.environ, {"FAKE_NO_GPU": "1"}):
            self.wait_ready()

    def test_closes_when_idle(self):
        with patch.object(offline, "IDLE_SECONDS", 0):
            self.wait_ready()
            proc = self.t._proc
            time.sleep(6)
            self.assertIsNotNone(proc.poll())

    def test_old_models_removed_but_nothing_else(self):
        old = offline.OLD_MODELS_DIR
        os.makedirs(os.path.join(old, "ja_en"))
        open(os.path.join(old, "ja_en", "sentencepiece.model"), "w").close()
        os.makedirs(os.path.join(old, "my stuff"))
        offline.OfflineTranslator._remove_old_models()
        self.assertEqual(os.listdir(old), ["my stuff"])

    def test_engine_reports_progress_then_translates(self):
        with patch.object(offline, "offline_translator", self.t):
            with self.assertRaises(engines.ModelNotReady):
                engines.Offline().translate("ホーム", "ja", "en")
            self.wait_ready()
            self.assertEqual(engines.Offline().translate("ホーム", "ja", "en"), "EN ホーム")


if __name__ == "__main__":
    unittest.main()
