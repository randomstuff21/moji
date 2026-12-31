"""The offline translator's answer can come word by word or in one piece. Runs on Windows too, unlike test_offline.py."""
import tests  # first: a temporary settings folder, and hands off the mouse

import json
import unittest

from meikipop.translate import offline


class Response:
    def __init__(self, *lines):
        self.lines, self.closed = lines, False

    def __enter__(self):
        return self

    def __exit__(self, *error):
        self.closed = True

    def iter_lines(self):
        return iter(self.lines)


def piece(word, ended=None):
    return b"data: " + json.dumps({"choices": [{"delta": {"content": word}, "finish_reason": ended}]}).encode()


class TestAnswers(unittest.TestCase):
    def listen(self, *lines, dropped=False):
        self.response = Response(*lines)
        return offline.OfflineTranslator._listen(self.response, offline._Job("ホーム", 0, dropped))

    def test_word_by_word(self):
        self.assertEqual(self.listen(piece(None), b"", piece("Main"), b"", piece(" menu"), b"", piece("", "stop"), b"", b"data: [DONE]"),
                         ("Main menu", "stop"))

    def test_in_one_piece(self):
        whole = json.dumps({"choices": [{"message": {"content": "Main menu"}, "finish_reason": "length"}]}).encode()
        self.assertEqual(self.listen(whole), ("Main menu", "length"))

    def test_a_dropped_text_is_stopped(self):
        with self.assertRaises(offline._Dropped):
            self.listen(piece("Main"), dropped=True)
        self.assertTrue(self.response.closed)


if __name__ == "__main__":
    unittest.main()
