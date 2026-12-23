import tests  # first: a temporary settings folder, and hands off the mouse

import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from PIL import Image

from meikipop.config.config import config
from meikipop.ocr.hit_scan import HitScanner
from meikipop.ocr.interface import BoundingBox, Paragraph, Word
from meikipop.ocr.nearby import ScreenText
from meikipop.ocr.providers.glensv2.provider import GoogleLensOcrV2 as Lens
from meikipop.ocr.providers.owocr.provider import OwocrWebsocketProvider as Owocr
from meikipop.ocr.providers.screenai.provider import ScreenAiOcr
from meikipop.utils.lastest_queue import LatestValueQueue

W, H = 2000, 1000


def text_at(text, x, y, w, h, img_w, img_h):
    box = BoundingBox((x + w / 2) / img_w, (y + h / 2) / img_h, w / img_w, h / img_h)
    return Paragraph(text, [Word(text, "", box)], box, False)


class FakeEngine:
    runs_locally = True

    def __init__(self, *found):
        self.found = found  # (text, x, y, w, h) in pixels of the scanned image
        self.sizes = []

    def scan(self, image):
        self.sizes.append(image.size)
        return [text_at(*f, *image.size) for f in self.found]


def screen(engine, paragraphs=(), size=(W, H)):
    return ScreenText(paragraphs, Image.new("RGB", size), engine, threading.Lock())


class TestLookCloser(unittest.TestCase):
    def test_boxes_are_moved_back_to_the_full_screen(self):
        # mouse at (1000, 500), so the 800x500 area starts at (600, 250)
        s = screen(FakeEngine(("猫", 390, 240, 20, 20)))
        self.assertTrue(s.look_closer(0.5, 0.5))
        for box in (s.paragraphs[0].box, s.paragraphs[0].words[0].box):
            self.assertAlmostEqual(box.center_x * W, 1000)
            self.assertAlmostEqual(box.center_y * H, 500)
            self.assertAlmostEqual(box.width * W, 20)
            self.assertAlmostEqual(box.height * H, 20)

    def test_area_stays_on_the_screen_in_a_corner(self):
        engine = FakeEngine(("猫", 10, 10, 20, 20))
        s = screen(engine)
        s.look_closer(0.01, 0.02)
        self.assertEqual(engine.sizes, [(800, 500)])
        self.assertAlmostEqual(s.paragraphs[0].box.center_x * W, 20)

    def test_each_spot_is_checked_once(self):
        engine = FakeEngine()
        s = screen(engine)
        for x in (0.5, 0.5, 0.55):
            self.assertFalse(s.look_closer(x, 0.5))
        self.assertEqual(len(engine.sizes), 1)
        s.look_closer(0.8, 0.5)
        self.assertEqual(len(engine.sizes), 2)

    def test_online_engines_never_get_a_second_picture(self):
        engine = FakeEngine(("猫", 390, 240, 20, 20))
        engine.runs_locally = False
        self.assertFalse(screen(engine).look_closer(0.5, 0.5))
        self.assertEqual(engine.sizes, [])
        self.assertFalse(Lens.runs_locally)
        self.assertFalse(Owocr.runs_locally)
        self.assertTrue(ScreenAiOcr.runs_locally)

    def test_small_scan_areas_and_a_mouse_outside_are_skipped(self):
        engine = FakeEngine()
        screen(engine, size=(700, 400)).look_closer(0.5, 0.5)
        screen(engine).look_closer(1.2, 0.5)
        self.assertEqual(engine.sizes, [])

    def test_cut_off_text_is_dropped_unless_the_mouse_is_on_it(self):
        s = screen(FakeEngine(("cut off", 700, 100, 100, 20), ("long line", 0, 240, 800, 20)))
        s.look_closer(0.5, 0.5)
        self.assertEqual([p.full_text for p in s.paragraphs], ["long line"])


class TestHitScanner(unittest.TestCase):
    def setUp(self):
        for name, value in (("is_enabled", True), ("translate_enabled", False)):
            self.addCleanup(setattr, config, name, getattr(config, name))
            setattr(config, name, value)

    def run_scanner(self, screen_text, hotkey=True, mouse=(1000, 500)):
        looked_up = []
        state = SimpleNamespace(running=True, hit_scan_queue=LatestValueQueue(),
                                lookup_queue=SimpleNamespace(put=looked_up.append))
        scanner = HitScanner(state, SimpleNamespace(is_virtual_hotkey_down=lambda: hotkey, get_mouse_pos=lambda: mouse),
                             SimpleNamespace(get_scan_geometry=lambda: (0, 0, W, H)))
        with mock.patch("meikipop.ocr.hit_scan.magpie_manager.transform_raw_to_visual", side_effect=lambda pos, _: pos):
            scanner.start()
            state.hit_scan_queue.put(screen_text)
            time.sleep(0.3)
            state.running = False
            state.hit_scan_queue.trigger()
            scanner.join(2)
        return looked_up

    def test_missed_character_is_found(self):
        self.assertEqual(self.run_scanner(screen(FakeEngine(("猫", 390, 240, 20, 20)))), [None, "猫"])

    def test_no_second_scan_when_the_first_found_the_text(self):
        engine = FakeEngine(("wrong", 390, 240, 20, 20))
        found = [text_at("猫", 990, 490, 20, 20, W, H)]
        self.assertEqual(self.run_scanner(screen(engine, found)), ["猫"])
        self.assertEqual(engine.sizes, [])

    def test_no_second_scan_without_the_hotkey_or_in_translate_mode(self):
        engine = FakeEngine(("猫", 390, 240, 20, 20))
        self.run_scanner(screen(engine), hotkey=False)
        config.translate_enabled = True
        self.run_scanner(screen(engine))
        self.assertEqual(engine.sizes, [])

    def test_no_text_at_all(self):
        self.assertEqual(self.run_scanner(None), [None])


if __name__ == "__main__":
    unittest.main()
