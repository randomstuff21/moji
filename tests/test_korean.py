"""Korean from the text on the screen to the translation request, with its spaces. Lookup stays Japanese only,
and Japanese and Chinese are still joined without spaces. No screenshot is taken and nothing is sent."""
import tests  # first: a temporary settings folder, and hands off the mouse

import threading
import unittest
from types import SimpleNamespace as N
from unittest import mock

from PIL import Image

from meikipop.config.config import config
from meikipop.ocr.interface import BoundingBox, Paragraph, Word
from meikipop.ocr.ocr import DEFAULT_PROVIDER, FALLBACK_PROVIDER
from meikipop.ocr.providers.glensv2 import provider as glens
from meikipop.ocr.providers.meikiocr.provider import MeikiOcrProvider
from meikipop.ocr.providers.mida_vocr6.provider import MidaVocr6Provider
from meikipop.ocr.providers.owocr.provider import OwocrWebsocketProvider
from meikipop.ocr.providers.postprocessing import group_lines_into_paragraphs, is_korean, is_wanted, \
    join_korean_words
from meikipop.ocr.providers.screenai.chrome_screen_ai_pb2 import VisualAnnotation
from meikipop.ocr.providers.screenai.provider import ScreenAiOcr
from meikipop.translate import engines, offline, worker as worker_module
from meikipop.translate.worker import TranslateWorker, _clean, _has_source_text

BLACK = b"\0" * 4_000_000  # an empty screenshot
KOREAN, MIXED = ("재료가", "부족합니다."), ("Press", "Start", "버튼을", "눌러")


class KoreanCase(unittest.TestCase):
    def setUp(self):
        for name, value in (("translate_enabled", True), ("translate_source_lang", "ko"),
                            ("translate_target_lang", "en"), ("translate_area", "1"), ("translate_style", "solid"),
                            ("ocr_provider", DEFAULT_PROVIDER)):
            patch = mock.patch.object(config, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def texts(self, paragraphs):
        for p in paragraphs:  # HitScanner counts letters in the words to find the place in the text
            self.assertEqual("".join(w.text for w in p.words), p.full_text)
        return [p.full_text for p in paragraphs]


def screen_ai_line(*words, y=10, space=True):
    def box(x, w):
        return N(x=x, y=y, width=w, height=20)
    n, out = 0, []
    for i, word in enumerate(words):
        out.append(N(utf8_string=word, has_space_after=space and i < len(words) - 1,
                     symbols=[N(utf8_string=c, bounding_box=box(20 * (n + k), 20)) for k, c in enumerate(word)]))
        n += len(word)
    return N(words=out, bounding_box=box(0, 20 * n), direction=1)


class TestScreenAi(KoreanCase):
    def read(self, *lines):
        return self.texts(ScreenAiOcr._transform(None, N(lines=lines), 1000, 1000))

    def test_korean_keeps_its_spaces(self):
        self.assertEqual(self.read(screen_ai_line(*KOREAN)), ["재료가 부족합니다."])

    def test_english_words_in_a_korean_line_keep_theirs(self):
        self.assertEqual(self.read(screen_ai_line(*MIXED)), ["Press Start 버튼을 눌러"])

    def test_no_space_where_the_engine_saw_none(self):
        self.assertEqual(self.read(screen_ai_line("20%", "증가", space=False)), ["20%증가"])

    def test_two_korean_lines_are_joined_with_a_space(self):
        self.assertEqual(self.read(screen_ai_line("어제", "왜"), screen_ai_line("전화", "안", "받았어?", y=40)),
                         ["어제 왜 전화 안 받았어?"])

    def test_japanese_and_chinese_are_joined_without_spaces(self):
        self.assertEqual(self.read(screen_ai_line("昨日", "は"), screen_ai_line("ごめん", y=40)), ["昨日はごめん"])
        self.assertEqual(self.read(screen_ai_line("体力", "不足"), screen_ai_line("无法出战", y=40)), ["体力不足无法出战"])

    def test_a_word_that_was_read_upside_down_is_read_again(self):
        """Over a film, 오늘은 is sometimes read as 긍륵어. The box then starts at its bottom right corner."""
        def answer(*lines):
            response = VisualAnnotation()
            for text, x, y, width, angle in lines:
                line = response.lines.add()
                word = line.words.add(utf8_string=text)
                boxes = [line.bounding_box, word.bounding_box]
                for c in text:
                    boxes.append(word.symbols.add(utf8_string=c).bounding_box)
                for box in boxes:
                    box.x, box.y, box.width, box.height, box.angle = x, y, width, 20, angle
            return response
        turned = answer(("긍륵어", 260, 120, 60, 180), ("날씨가", 270, 100, 60, 0), ("다른", 200, 300, 40, 0))
        for again, expected in ((answer(("오늘은날씨가", 20, 20, 130, 0)), ["오늘은날씨가", "다른"]),
                                (answer(("긍륵어", 80, 40, 60, 180)), ["긍륵어 날씨가", "다른"]), (None, ["긍륵어 날씨가", "다른"])):
            response = VisualAnnotation()
            response.CopyFrom(turned)
            cutouts = []
            engine = N(_read=lambda image: cutouts.append(image.size) or again)
            ScreenAiOcr._read_turned_rows_again(engine, Image.new("RGB", (1000, 500)), response)
            self.assertEqual(cutouts, [(170, 60)])  # only that row
            found = ScreenAiOcr._transform(None, response, 1000, 500)
            self.assertEqual(self.texts(found), expected)
            self.assertAlmostEqual((found[0].box.center_x - found[0].box.width / 2) * 1000, 200)
            self.assertAlmostEqual(found[0].box.center_y * 500, 110)

    def test_text_without_a_known_language_is_skipped(self):
        self.assertEqual(self.read(screen_ai_line("Settings", "10:02")), [])

    def test_lookup_mode_works_as_before(self):
        config.translate_enabled = False
        self.assertEqual(self.read(screen_ai_line(*KOREAN)), [])
        self.assertEqual(self.read(screen_ai_line(*KOREAN), screen_ai_line("昨日", "は", y=40)), ["昨日は"])
        self.assertEqual(self.read(screen_ai_line("昨日の", "한국", "드라마")), ["昨日の한국드라마"])


class TestOtherEngines(KoreanCase):
    def lens(self, *words):
        box = N(center_x=0.5, center_y=0.5, width=0.2, height=0.05)
        line = N(geometry=N(bounding_box=box), words=[
            N(plain_text=w, text_separator=" " if i < len(words) - 1 else None, geometry=N(bounding_box=box))
            for i, w in enumerate(words)])
        answer = N(objects_response=N(text=N(text_layout=N(paragraphs=[N(writing_direction=None, lines=[line])]))))
        provider = glens.GoogleLensOcrV2()
        provider._session = mock.Mock()
        from PIL import Image
        with mock.patch.object(glens, "LensOverlayServerResponse", return_value=N(FromString=lambda _: answer)):
            return self.texts(provider.scan(Image.new("RGB", (50, 50))))

    def owocr(self, *words):
        box = dict(center_x=0.5, center_y=0.5, width=0.4, height=0.05)
        return self.texts(OwocrWebsocketProvider._transform_to_meikipop_format(None, {"paragraphs": [{"lines": [
            {"bounding_box": box, "words": [{"text": w, "separator": " " if i < len(words) - 1 else "\n",
                                             "bounding_box": box} for i, w in enumerate(words)]}]}]}))

    def test_spaces(self):
        for read in (self.lens, self.owocr):
            with self.subTest(read.__name__):
                self.assertEqual(read(*KOREAN), ["재료가 부족합니다."])
                self.assertEqual(read(*MIXED), ["Press Start 버튼을 눌러"])
                self.assertEqual(read("昨日", "は"), ["昨日は"])

    def test_lens_skips_korean_in_lookup_mode(self):
        config.translate_enabled = False
        self.assertEqual(self.lens(*KOREAN), [])
        self.assertEqual(self.lens("昨日の", "한국"), ["昨日の한국"])

    def test_all_engines_share_one_check(self):
        for text, translating, lookup in (("강화", True, False), ("ㅋㅋ", True, False), ("やめる", True, True),
                                          ("背包", True, True), ("OK 10:02", False, False)):
            config.translate_enabled = True
            self.assertEqual(is_wanted(text), translating, text)
            config.translate_enabled = False
            self.assertEqual((is_wanted(text), is_korean(text)), (lookup, False), text)

    def test_who_can_read_korean(self):
        self.assertEqual([p.reads_korean for p in (ScreenAiOcr, glens.GoogleLensOcrV2, MeikiOcrProvider,
                                                   MidaVocr6Provider, OwocrWebsocketProvider)],
                         [True, True, False, False, None])


class TestJoining(KoreanCase):
    def parts(self, *parts):
        """Parts of rows as (text, left, right, middle, height), in a picture that is as wide as it is high."""
        lines = [Paragraph(t, [Word(c, "", BoundingBox((x0 + x1) / 2, y, .01, h)) for c in t],
                           BoundingBox((x0 + x1) / 2, y, x1 - x0, h), False) for t, x0, x1, y, h in parts]
        return [p.full_text for p in join_korean_words(lines, 1.0)]

    def test_a_row_that_was_read_in_parts_is_one_sentence(self):
        self.assertEqual(self.parts(("가자", .72, .79, .84, .063), ("오늘은", .2, .31, .843, .06), ("날씨가", .33, .69, .846, .07)),
                         ["오늘은 날씨가 가자"])

    def test_other_texts_are_not_joined(self):
        self.assertEqual(self.parts(("메뉴", .1, .2, .5, .06), ("설정", .3, .4, .5, .06)), ["메뉴", "설정"])      # too far apart
        self.assertEqual(self.parts(("메뉴", .1, .2, .5, .06), ("설정", .22, .4, .56, .06)), ["메뉴", "설정"])    # another row
        self.assertEqual(self.parts(("메뉴", .1, .2, .5, .06), ("설정", .22, .4, .5, .03)), ["메뉴", "설정"])     # another size
        self.assertEqual(self.parts(("今日", .1, .2, .5, .06), ("天気", .22, .4, .5, .06)), ["今日", "天気"])     # not Korean

    def test_the_letters_still_add_up_to_the_text(self):
        lines = [Paragraph(t, [Word(c, "", BoundingBox(x, .5, .01, .06)) for c in t], BoundingBox(x, .5, .1, .06), False)
                 for t, x in (("오늘은", .2), ("날씨가", .32))]
        joined, = join_korean_words(lines, 1.0)
        self.assertEqual("".join(w.text for w in joined.words), joined.full_text)
        self.assertEqual(lines[0].words[-1].text, "은")  # what was given stays as it was

    def test_grouping_leaves_the_given_words_alone(self):
        word = Word("가", "", BoundingBox(0.1, 0.1, 0.1, 0.02))
        lines = [Paragraph("가", [word], BoundingBox(0.1, y, 0.1, 0.02), False) for y in (0.1, 0.12)]
        self.assertEqual(self.texts(group_lines_into_paragraphs(list(lines))), ["가 가"])
        self.assertEqual(word.text, "가")
        config.translate_enabled = False
        self.assertEqual(self.texts(group_lines_into_paragraphs(list(lines))), ["가가"])

    def test_line_breaks_become_spaces_only_in_korean(self):
        self.assertEqual(_clean("어제 왜\n전화 안 받았어?"), "어제 왜 전화 안 받았어?")
        self.assertEqual(_clean("昨日は\nごめん"), "昨日はごめん")
        self.assertEqual(_clean("体力不足\n无法出战"), "体力不足无法出战")
        self.assertTrue(_has_source_text("강화"))


class TestWorker(KoreanCase):
    def setUp(self):
        super().setUp()
        self.backend = N(NAME=DEFAULT_PROVIDER, reads_korean=True, scan=lambda image: ScreenAiOcr._transform(
            None, N(lines=[screen_ai_line("어제", "왜"), screen_ai_line("전화", "안", "받았어?", y=40)]), 1000, 1000))
        self.worker = TranslateWorker(N(running=False), N(ocr_lock=threading.Lock(), ocr_backend=self.backend))
        worker_module.remembered_translations.clear()  # from another test
        patch = mock.patch.object(worker_module, "open_windows", lambda: ()); patch.start(); self.addCleanup(patch.stop)
        self.shown, self.notices = [], []
        self.worker.signals.result.connect(lambda area, blocks: self.shown.append([b.translated for b in blocks]))
        self.worker.signals.notice.connect(self.notices.append)

    def scan(self, times=1):
        shot = N(raw=BLACK, bgra=BLACK, size=(1000, 1000), width=1000, height=1000)
        with mock.patch.object(worker_module.mss, "mss") as mss, \
                mock.patch.object(worker_module, "SETTLE", 0):
            mss.return_value.__enter__.return_value.grab.return_value = shot
            for _ in range(times):
                self.worker._tick({"left": 0, "top": 0, "width": 1000, "height": 1000})

    def test_korean_reaches_the_translator_with_spaces(self):
        config.translate_engine, before = engines.MicrosoftFree.NAME, config.translate_engine
        self.addCleanup(setattr, config, "translate_engine", before)
        reply = mock.Mock(status_code=200, json=lambda: [{"translations": [{"text": "Why didn't you answer?"}]}])
        for source in ("ko", "auto"):
            config.translate_source_lang = source
            self.worker.reset()
            self.worker.cache.clear()
            with mock.patch.object(engines.requests, "post", return_value=reply) as post:
                self.scan(2)
            self.assertEqual(post.call_args.kwargs["json"], ["어제 왜 전화 안 받았어?"])
            self.assertEqual(post.call_args.kwargs["params"]["from"], "ko")
            self.assertEqual(self.shown[-1], ["Why didn't you answer?"])

    def test_auto_detect_stays_automatic_for_everything_else(self):
        config.translate_source_lang = "auto"
        used = []
        engine = N(translate_batch=lambda texts, source, target, key: used.append(source) or ["x"] * len(texts))
        with mock.patch.object(worker_module, "get_engine", return_value=engine):
            for texts in (["やめる"], ["도감", "武器"], ["背包"], ["DLC Season Pass 구매하기"], ["도감"]):
                self.assertEqual(self.worker._translate(texts), ["x"] * len(texts))
        self.assertEqual(used, ["auto", "auto", "auto", "ko"])  # the last one was remembered

    def test_every_translator_gets_the_korean_code(self):
        texts = ["재료가 부족합니다."]
        google = mock.Mock(status_code=200, json=lambda: [[["Not enough materials.", texts[0]]], None, "ko"])
        with mock.patch.object(engines.requests, "get", return_value=google) as get:
            self.assertEqual(engines.GoogleFree().translate_batch(texts, "ko", "en"), ["Not enough materials."])
        self.assertEqual((get.call_args.kwargs["params"]["sl"], get.call_args.kwargs["params"]["q"]), ("ko", texts[0]))
        with mock.patch.object(offline.offline_translator, "status", return_value=None), \
                mock.patch.object(offline.offline_translator, "translate_many", return_value=["x"]) as many:
            engines.Offline().translate_batch(texts, "ko", "en")
        self.assertEqual(many.call_args.args[:2], (texts, "English"))

    def use_meiki(self, chosen=FALLBACK_PROVIDER):
        config.ocr_provider = chosen
        self.worker.ocr_processor.ocr_backend = N(NAME=FALLBACK_PROVIDER, reads_korean=False,
                                                  scan=mock.Mock(return_value=[]))

    def test_says_when_the_engine_cannot_read_korean(self):
        self.use_meiki()
        self.scan(3)
        self.assertEqual(len(self.shown), 1)  # once, so it doesn't flicker
        self.assertIn("Meiki OCR (On This PC) can't read Korean. Choose Chrome Screen AI", self.shown[0][0])
        self.assertTrue(self.shown[0][0].startswith("⚠"))
        self.worker.ocr_processor.ocr_backend.scan.assert_not_called()
        self.worker._translate = lambda texts: ["Hello"] * len(texts)
        self.worker.ocr_processor.ocr_backend = self.backend  # the user picked another engine
        self.scan(2)
        self.assertEqual(self.shown[1:], [[], ["Hello"]])

    def test_does_not_suggest_an_engine_that_could_not_load(self):
        self.use_meiki(chosen=DEFAULT_PROVIDER)
        self.scan()
        self.assertIn("couldn't be loaded. Restart Moji", self.shown[0][0])

    def test_auto_detect_mentions_it_once_and_keeps_reading(self):
        config.translate_source_lang = "auto"
        self.use_meiki()
        self.scan()
        self.worker.reset()
        self.scan()
        self.assertEqual((len(self.notices), self.shown), (1, []))
        self.worker.ocr_processor.ocr_backend.scan.assert_called()

    def test_no_message_for_japanese(self):
        config.translate_source_lang = "ja"
        self.use_meiki()
        self.scan()
        self.assertEqual((self.notices, self.shown), ([], []))


if __name__ == "__main__":
    unittest.main()
