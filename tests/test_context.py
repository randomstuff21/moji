"""The offline translator gets earlier lines and nearby text as context. Nothing is started or sent."""
import tests  # first: a temporary settings folder, and hands off the mouse

import unittest
from types import SimpleNamespace
from unittest import mock

from meikipop.config.config import config
from meikipop.translate import engines, offline
from meikipop.translate.worker import TranslatedBlock, TranslateWorker


def block(original, translated="", x=0.1, y=0.1):
    return TranslatedBlock(original, translated, x, y, 0.1, 0.05)


class TestDescribeContext(unittest.TestCase):
    def test_empty_without_context(self):
        self.assertEqual(offline.describe_context("やめる"), "")
        self.assertEqual(offline.describe_context("やめる", nearby=["やめる"]), "")

    def test_earlier_lines_stay_in_order_and_the_text_itself_is_left_out(self):
        text = offline.describe_context("三", [("一", "One"), ("二", "Two"), ("三", "Three")], ["三", "四"])
        self.assertLess(text.index("一 → One"), text.index("二 → Two"))
        self.assertNotIn("三", text)
        self.assertTrue(text.endswith("Other text on the same screen:\n四"))

    def test_long_context_keeps_the_newest_lines(self):
        lines = [(f"{i}" * 200, "x") for i in range(1, 6)]
        text = offline.describe_context("テスト", lines, ["あ" * 500])
        self.assertIn("5" * 200, text)
        self.assertNotIn("1" * 200, text)
        self.assertNotIn("あ", text)


class TestRequests(unittest.TestCase):
    def test_each_text_is_sent_with_its_own_context(self):
        translator = offline.OfflineTranslator()
        translator._url = "http://pretend"
        prompts = []

        def post(url, timeout, json):
            prompts.append(json["messages"][0]["content"])
            return mock.Mock(json=lambda: {"choices": [{"message": {"content": "ok"}}]})

        with mock.patch.object(translator, "_running", return_value=True), \
                mock.patch.object(translator._http, "post", post):
            self.assertEqual(translator.translate_many(["一", "二"], "English", ["", "Around: 三"]), ["ok", "ok"])
        with_context = next(p for p in prompts if p.endswith("二"))
        self.assertIn("Around: 三", with_context)
        self.assertNotIn("Around", next(p for p in prompts if p.endswith("一")))


class TestWorker(unittest.TestCase):
    def setUp(self):
        self.worker = TranslateWorker(SimpleNamespace(running=False), mock.MagicMock())

    def test_nearest_text_comes_first(self):
        found = [("遠い", 0.8, 0.9, 0.1, 0.05), ("近い", 0.1, 0.2, 0.1, 0.05), ("やめる", 0.1, 0.1, 0.1, 0.05)]
        self.worker._note_nearby([("やめる", 0.0, 0.0, 0.1, 0.05)], found)
        self.assertEqual(self.worker.nearby["やめる"], ["近い", "遠い"])

    def test_remembers_dialogue_but_not_errors_or_whole_screens(self):
        self.worker._note_recent([block("昨日はごめん", "Sorry about yesterday")])
        self.worker._note_recent([block("怒ってるの？", "⚠ failed")])
        self.assertEqual(list(self.worker.recent), [("昨日はごめん", "Sorry about yesterday")])
        self.worker._note_recent([block(f"メニュー{i}", "Menu") for i in range(5)])
        self.assertFalse(self.worker.recent)

    def test_reset_forgets_the_context(self):
        self.worker._note_recent([block("昨日はごめん", "Sorry about yesterday")])
        self.worker.reset()
        self.assertEqual(self.worker._context("次の行"), "")

    def test_online_services_never_receive_the_context(self):
        self.worker._note_recent([block("秘密の話だよ", "It's a secret")])
        reply = mock.Mock(status_code=200, json=lambda: [{"translations": [{"text": "Next"}]}])
        with mock.patch.object(config, "translate_engine", engines.MicrosoftFree.NAME), \
                mock.patch.object(engines.requests, "post", return_value=reply) as post:
            self.assertEqual(self.worker._translate(["次の行"]), ["Next"])
        self.assertNotIn("秘密", str(post.call_args))


class TestRepeatedInstructions(unittest.TestCase):
    """With very short text, the model sometimes answers with its own instructions."""

    def ask(self, *answers, context="Other text on the same screen:\n뉴스"):
        translator = offline.OfflineTranslator()
        replies = [mock.Mock(json=lambda a=a: {"choices": [{"message": {"content": a}}]}) for a in answers]
        translator._http = mock.Mock()
        translator._http.post.side_effect = replies
        result = translator._translate_one("http://pc", "알림", "English", context)
        return result, [c.kwargs["json"]["messages"][-1]["content"] for c in translator._http.post.call_args_list]

    def test_asks_again_without_context(self):
        result, sent = self.ask("[Background Information]\nOther text on the same screen:\nNews", "Notice")
        self.assertEqual((result, len(sent)), ("Notice", 2))
        self.assertIn("뉴스", sent[0])
        self.assertNotIn("뉴스", sent[1])

    def test_a_good_answer_is_kept(self):
        self.assertEqual(self.ask("[Source Text]\nNotice")[0], "Notice")
        result, sent = self.ask("[Breaking] News")
        self.assertEqual((result, len(sent)), ("[Breaking] News", 1))

    def test_a_word_that_the_model_broke_off(self):
        self.assertEqual(self.ask("Une")[0], "Unequip")
        self.assertEqual(self.ask("Unequip all")[0], "Unequip all")
        self.assertEqual(self.ask("Unexplored")[0], "Unexplored")


if __name__ == "__main__":
    unittest.main()
