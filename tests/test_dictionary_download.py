"""The dictionary download. Uses temporary folders and a small web server on this PC, never the internet."""
import tests  # first: a temporary settings folder, and hands off the mouse

import functools
import hashlib
import http.server
import pickle
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from meikipop.config.config import config
from meikipop.dictionary import customdict
from meikipop.dictionary.customdict import Dictionary
from meikipop.gui import dictionary_setup
from meikipop.gui.dictionary_setup import DAMAGED, NO_CONNECTION, NOT_SAVED, ensure_dictionary
from meikipop.utils import download
from meikipop.utils.downloads import MojiFiles

CONTENT = {"entries": {1: [{"glosses": ["cat"], "pos": ["n"], "tags": []}]}, "lookup_map": {"猫": [("猫", "ねこ", 5, 1)]},
           "kanji_entries": {}, "deconjugator_rules": []}


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


class DictionaryDownloadTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data, self.web = Path(folder.name) / "data", Path(folder.name) / "web"
        self.data.mkdir()
        self.web.mkdir()
        self.path = self.data / "dictionary.pkl"
        server = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), functools.partial(QuietHandler, directory=str(self.web)))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.publish(CONTENT)
        self.ask = mock.Mock(return_value=False)
        for patch in (mock.patch.object(customdict, "DICTIONARY_URL",
                                        f"http://127.0.0.1:{server.server_port}/dictionary.zip"),
                      mock.patch.object(customdict, "DICTIONARY_SHA256", self.sha()),
                      mock.patch.object(download, "RETRY_WAIT", 0),
                      mock.patch.object(dictionary_setup.dialogs, "ask", self.ask),
                      mock.patch.object(config, "validated_dict_ts", 0), mock.patch.object(config, "save")):
            patch.start()
            self.addCleanup(patch.stop)

    def publish(self, content):
        with zipfile.ZipFile(self.web / "dictionary.zip", "w") as zf:
            zf.writestr("dictionary.pkl", pickle.dumps(content))

    def sha(self):
        return hashlib.sha256((self.web / "dictionary.zip").read_bytes()).hexdigest()

    def files(self):
        return sorted(p.name for p in self.data.iterdir())

    def test_right_file_is_installed_and_loads(self):
        self.assertTrue(ensure_dictionary(str(self.path)))
        self.ask.assert_not_called()
        self.assertEqual(self.files(), ["dictionary.downloaded.json", "dictionary.pkl"])
        dictionary = Dictionary()
        self.assertTrue(dictionary.load_dictionary(str(self.path)))
        self.assertIn("猫", dictionary.lookup_map)
        self.assertFalse(MojiFiles(self.data, self.data, self.data).dictionary_may_be_users())

    def test_wrong_file_is_deleted_without_being_opened(self):
        self.publish({"entries": "something else"})
        with mock.patch.object(customdict.zipfile, "ZipFile") as unzip, \
                mock.patch.object(customdict.pickle, "load") as load:
            self.assertFalse(ensure_dictionary(str(self.path)))
        unzip.assert_not_called()
        load.assert_not_called()
        self.assertEqual(self.files(), [])
        self.assertEqual(self.ask.call_args[0][1:], (DAMAGED, "Try Again", "Close Moji"))
        self.assertFalse(self.ask.call_args[1]["take_focus"])  # typing elsewhere must not close the message

    def test_try_again_downloads_again(self):
        right = (self.web / "dictionary.zip").read_bytes()
        self.publish("damaged")

        def repaired(*args, **kwargs):
            (self.web / "dictionary.zip").write_bytes(right)
            return True

        self.ask.side_effect = repaired
        self.assertTrue(ensure_dictionary(str(self.path)))
        self.ask.assert_called_once()
        self.assertTrue(self.path.exists())

    def test_missing_page_explains_and_leaves_nothing(self):
        (self.web / "dictionary.zip").unlink()
        self.assertFalse(ensure_dictionary(str(self.path)))
        self.assertEqual(self.ask.call_args[0][1], NO_CONNECTION)
        self.assertEqual(self.files(), [])

    def test_full_disk_explains(self):
        with mock.patch.object(dictionary_setup, "download_dictionary", side_effect=OSError(28, "No space left")):
            self.assertFalse(ensure_dictionary(str(self.path)))
        self.assertEqual(self.ask.call_args[0][1], NOT_SAVED)

    def test_own_dictionary_is_used_without_check_or_download(self):
        own = pickle.dumps({**CONTENT, "lookup_map": {"犬": [("犬", "いぬ", 7, 1)]}})
        self.path.write_bytes(own)
        with mock.patch.object(customdict, "download_file") as fetch:
            self.assertTrue(ensure_dictionary(str(self.path)))
        fetch.assert_not_called()
        dictionary = Dictionary()
        self.assertTrue(dictionary.load_dictionary(str(self.path)))
        self.assertIn("犬", dictionary.lookup_map)
        self.assertEqual(self.path.read_bytes(), own)
        self.assertTrue(MojiFiles(self.data, self.data, self.data).dictionary_may_be_users())

    def test_dictionary_imported_during_the_download_is_kept(self):
        real = customdict.download_file

        def slow(*args):
            real(*args)
            self.path.write_bytes(b"mine")

        with mock.patch.object(customdict, "download_file", slow):
            self.assertTrue(ensure_dictionary(str(self.path)))
        self.assertEqual(self.path.read_bytes(), b"mine")
        self.assertEqual(self.files(), ["dictionary.pkl"])

    def test_unfinished_download_continues_and_can_be_removed(self):
        part = self.data / f"{customdict.DICTIONARY_RELEASE}.zip.part"
        part.write_bytes((self.web / "dictionary.zip").read_bytes()[:20])
        files = MojiFiles(self.data, self.data, self.data)
        self.assertEqual([d.key for d in files.list()], ["dictionary"])
        self.assertTrue(ensure_dictionary(str(self.path)))
        part.write_bytes(b"x")
        files.remove("dictionary")
        self.assertEqual(self.files(), [])


class PinnedDictionaryTest(unittest.TestCase):
    def test_link_is_a_dated_release_with_a_checksum(self):
        self.assertRegex(customdict.DICTIONARY_URL, r"/moji/releases/download/dictionary-\d{4}-\d\d-\d\d/")
        self.assertRegex(customdict.DICTIONARY_SHA256, r"^[0-9a-f]{64}$")


if __name__ == "__main__":
    unittest.main()
