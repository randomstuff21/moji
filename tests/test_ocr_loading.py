"""Which OCR engine gets used, and how Screen AI downloads itself. No internet or real engine needed."""
import tests  # first: a temporary settings folder, and hands off the mouse

import hashlib
import io
import logging
import os
import tempfile
import threading
import time
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from PyQt6.QtCore import Qt

from meikipop.config.config import Config, config
from meikipop.ocr import ocr
from meikipop.ocr.ocr import DEFAULT_PROVIDER, FALLBACK_PROVIDER, GOOGLE_LENS, OcrProcessor
from meikipop.ocr.providers.screenai import provider as screenai
from meikipop.utils import download
from meikipop.utils.download import DownloadCancelled, download_file


def setUpModule():
    logging.disable(logging.CRITICAL)  # the failures below are on purpose


def tearDownModule():
    logging.disable(logging.NOTSET)


def fake_provider(name, error=None, prepare=None):
    class Fake:
        NAME = name
        created = 0

        @classmethod
        def prepare(cls, progress, cancel):
            if prepare:
                prepare(progress, cancel)

        def __init__(self):
            if error:
                raise RuntimeError(error)
            type(self).created += 1

        def scan(self, image):
            return []
    return Fake


class TestDefault(unittest.TestCase):
    def load(self, text):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "config.ini")
            if text is not None:
                Path(path).write_text(text, encoding="utf-8")
            with patch("meikipop.config.config.CONFIG_PATH", path):
                fresh = object.__new__(Config)
                fresh._load()
                return fresh.ocr_provider

    def test_new_user_gets_screen_ai(self):
        self.assertEqual(self.load(None), DEFAULT_PROVIDER)

    def test_saved_choice_is_kept(self):
        for name in (FALLBACK_PROVIDER, GOOGLE_LENS):
            self.assertEqual(self.load(f"[Settings]\nocr_provider = {name}\n"), name)


class TestLoading(unittest.TestCase):
    def setUp(self):
        self.addCleanup(setattr, config, "ocr_provider", config.ocr_provider)
        self.save = patch.object(config, "save").start()
        self.addCleanup(patch.stopall)

    def processor(self, saved, **providers):
        found = {DEFAULT_PROVIDER: providers.get("screenai") or fake_provider(DEFAULT_PROVIDER),
                 FALLBACK_PROVIDER: providers.get("meiki") or fake_provider(FALLBACK_PROVIDER),
                 GOOGLE_LENS: fake_provider(GOOGLE_LENS),
                 "other": providers.get("other") or fake_provider("other")}
        config.ocr_provider = saved
        shared = SimpleNamespace(hit_scan_queue=MagicMock(), screenshot_trigger_event=threading.Event())
        with patch.object(OcrProcessor, "_discover_providers", return_value=found):
            p = OcrProcessor(shared, MagicMock())
        self.messages = []
        p.signals.status.connect(lambda text, stays: self.messages.append(text), Qt.ConnectionType.DirectConnection)
        self.addCleanup(p.cancel_loading)
        return p

    def load(self, p):
        p.start_loading()
        p._loader.join(5)
        self.assertFalse(p._loader.is_alive())

    def test_loads_the_saved_engine(self):
        for name in (DEFAULT_PROVIDER, FALLBACK_PROVIDER, GOOGLE_LENS):
            p = self.processor(name)
            self.load(p)
            self.assertEqual(p.ocr_backend.NAME, name)
            self.assertEqual(self.messages, [""])

    def test_failure_uses_meiki_and_is_not_saved(self):
        for saved, broken in ((DEFAULT_PROVIDER, {"screenai": fake_provider(DEFAULT_PROVIDER, "broken")}),
                              ("other", {"other": fake_provider("other", "broken")}),
                              ("no longer exists", {})):
            p = self.processor(saved, **broken)
            self.load(p)
            self.assertEqual(p.ocr_backend.NAME, FALLBACK_PROVIDER)
            self.assertEqual(config.ocr_provider, saved)
            self.save.assert_not_called()
            self.assertIn("Meiki", self.messages[-1])

    def test_retries_when_nothing_loads_and_never_uses_lens(self):
        p = self.processor(DEFAULT_PROVIDER, screenai=fake_provider(DEFAULT_PROVIDER, "offline"),
                           meiki=fake_provider(FALLBACK_PROVIDER, "offline"))
        with patch.object(ocr, "RETRY_SECONDS", 0.05):
            p.start_loading()
            time.sleep(0.2)
            self.assertIsNone(p.ocr_backend)
            self.assertIn("internet", self.messages[-1])
            p.available_providers[DEFAULT_PROVIDER] = fake_provider(DEFAULT_PROVIDER)  # back online
            p._loader.join(5)
        self.assertEqual(p.ocr_backend.NAME, DEFAULT_PROVIDER)
        self.assertEqual(p.available_providers[GOOGLE_LENS].created, 0)

    def slow_screen_ai(self):
        def prepare(progress, cancel):
            progress(42)
            if cancel.wait(5):
                raise DownloadCancelled()
        return fake_provider(DEFAULT_PROVIDER, prepare=prepare)

    def test_picking_another_engine_stops_the_download(self):
        p = self.processor(DEFAULT_PROVIDER, screenai=self.slow_screen_ai())
        p.start_loading()
        time.sleep(0.1)
        self.assertIn("42%", self.messages[-1])
        p.switch_provider(FALLBACK_PROVIDER)
        p._loader.join(2)
        self.assertFalse(p._loader.is_alive())
        self.assertEqual((p.ocr_backend.NAME, config.ocr_provider), (FALLBACK_PROVIDER, FALLBACK_PROVIDER))
        self.assertEqual(self.messages[-1], "")

    def test_failed_switch_keeps_choice_and_resumes_download(self):
        p = self.processor(DEFAULT_PROVIDER, screenai=self.slow_screen_ai(), other=fake_provider("other", "broken"))
        p.start_loading()
        p.switch_provider("other")
        self.assertEqual(config.ocr_provider, DEFAULT_PROVIDER)
        self.assertTrue(p._is_loading())

    def test_current_engine_works_during_download_except_lens(self):
        for name, during in ((FALLBACK_PROVIDER, FALLBACK_PROVIDER), (GOOGLE_LENS, None)):
            p = self.processor(name, screenai=self.slow_screen_ai())
            self.load(p)
            p.switch_provider(DEFAULT_PROVIDER)
            self.assertEqual(config.ocr_provider, DEFAULT_PROVIDER)
            self.assertEqual(p.ocr_backend.NAME if p.ocr_backend else None, during)
            p.cancel_loading()

    def test_choosing_the_active_fallback_saves_it(self):
        p = self.processor(DEFAULT_PROVIDER, screenai=fake_provider(DEFAULT_PROVIDER, "broken"))
        self.load(p)
        p.switch_provider(FALLBACK_PROVIDER)
        self.assertEqual(config.ocr_provider, FALLBACK_PROVIDER)
        self.save.assert_called_once()
        self.assertEqual(p.available_providers[FALLBACK_PROVIDER].created, 1)

    def test_screenshots_are_skipped_while_loading(self):
        p = self.processor(DEFAULT_PROVIDER, screenai=self.slow_screen_ai())
        p.shared_state.running = True
        p.shared_state.ocr_queue = MagicMock()

        def get():
            if p.shared_state.ocr_queue.get.call_count == 2:
                p.shared_state.running = False
            return object()
        p.shared_state.ocr_queue.get.side_effect = get
        p.run()
        p.shared_state.hit_scan_queue.put.assert_not_called()


class Server(BaseHTTPRequestHandler):
    data, cut, ranges = b"", 0, []

    def log_message(self, *args):
        pass

    def do_GET(self):
        cls = type(self)
        start = int((self.headers.get("Range") or "bytes=0-")[6:-1])
        cls.ranges.append(start)
        if start >= len(cls.data):
            self.send_response(416)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.send_response(206 if start else 200)
        self.send_header("Content-Length", str(len(cls.data) - start))
        self.end_headers()
        self.wfile.write(cls.data[start:cls.cut or None])
        cls.cut = 0  # only the first answer is cut short


class TestDownload(unittest.TestCase):
    def setUp(self):
        z = io.BytesIO()
        with zipfile.ZipFile(z, "w") as f:
            f.writestr(f"resources/{screenai.LIBRARY}", os.urandom(1_000_000))
        self.handler = type("H", (Server,), {"data": z.getvalue(), "ranges": []})
        self.sha = hashlib.sha256(z.getvalue()).hexdigest()
        server = ThreadingHTTPServer(("127.0.0.1", 0), self.handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.url = f"http://127.0.0.1:{server.server_port}/"
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.dest = str(self.dir / "file.zip")
        self.cancel = threading.Event()
        self.progress = []
        p = patch.object(download, "RETRY_WAIT", 0)
        p.start()
        self.addCleanup(p.stop)

    def get(self, sha=None):
        download_file(self.url, sha or self.sha, self.dest, self.progress.append, self.cancel)

    def test_interrupted_download_continues(self):
        self.handler.cut = 600_000
        self.get()
        self.assertEqual(Path(self.dest).read_bytes(), self.handler.data)
        self.assertEqual(len(self.handler.ranges), 2)
        self.assertGreater(self.handler.ranges[1], 0)
        self.assertEqual(self.progress, sorted(self.progress))

    def test_complete_partial_file_is_accepted(self):
        Path(self.dest + ".part").write_bytes(self.handler.data)
        self.get()
        self.assertTrue(os.path.exists(self.dest))

    def test_damaged_download_is_deleted(self):
        with self.assertRaises(RuntimeError):
            self.get(sha="0" * 64)
        self.assertEqual(os.listdir(self.dir), [])

    def test_cancel(self):
        self.cancel.set()
        with self.assertRaises(DownloadCancelled):
            self.get()
        self.assertFalse(os.path.exists(self.dest))

    def test_screen_ai_installs_once(self):
        with patch.multiple(screenai, MANUAL_DIR=self.dir / "manual", DOWNLOAD_DIR=self.dir / "auto",
                            PACKAGE_URL=self.url, PACKAGES={"test": ("id", self.sha)}, FREE_SPACE_NEEDED=0,
                            package_name=lambda: "test"):
            for _ in range(2):
                screenai.ScreenAiOcr.prepare(self.progress.append, self.cancel)
            self.assertEqual(screenai.find_resources(), self.dir / "auto" / screenai.VERSION / "resources")
            self.assertEqual(os.listdir(self.dir / "auto"), [screenai.VERSION])  # no leftovers
            manual = self.dir / "manual" / "resources"
            manual.mkdir(parents=True)
            (manual / screenai.LIBRARY).touch()
            self.assertEqual(screenai.find_resources(), manual)
        self.assertEqual(self.handler.ranges, [0])


if __name__ == "__main__":
    unittest.main()
