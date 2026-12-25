"""Goal "peek": holding a key shows the original, letting go brings the translation back at once and unchanged. Meanwhile
Japanese words can be looked up. The threads that find words are the real ones. Only the key, the mouse and the OCR are pretended."""
import tests  # first: a temporary settings folder, and hands off the mouse

import sys
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import numpy as np
from PyQt6.QtGui import QCursor, QImage, QPainter
from PyQt6.QtCore import QPoint

from meikipop.config.config import config
from meikipop.gui import guide, input as input_module
from meikipop.gui.input import PEEK_KEYS, InputLoop
from meikipop.gui.popup import Popup
from meikipop.gui.settings_dialog import SettingsDialog
from meikipop.gui.translate_overlay import InPlaceOverlay
from meikipop.main import SharedState
from meikipop.dictionary.lookup import DictionaryEntry, Lookup
from meikipop.ocr.hit_scan import HitScanner
from meikipop.ocr.interface import BoundingBox, Paragraph, Word
from meikipop.ocr.ocr import ScreenText
from meikipop.screenshot import screenmanager
from meikipop.translate.worker import TranslatedBlock
from meikipop.utils import open_windows
from tests.goals.features.fresh import FreshMoji

AREA = dict(left=100, top=200, width=800, height=300)


def translation(text="勉強する", english="I study", x=0.1, y=0.2):
    return TranslatedBlock(text, english, x, y, 0.3, 0.12, lines=((x * 800, y * 300, (x + 0.3) * 800, (y + 0.12) * 300),), size=30)


class TestPeek(FreshMoji):
    def setUp(self):
        self.held, self.mouse, self.looked_up, self.grabbed = False, (260, 278), [], []
        self.patch(mock.patch.object(input_module.PeekKey, "is_held", lambda key: self.held))
        self.patch(mock.patch.object(InputLoop, "get_mouse_pos", staticmethod(lambda: self.mouse)))
        super().setUp()
        config.translate_enabled, config.translate_area, config.translate_region = True, "region", "100,200,800,300"
        self.controller.worker.reset.reset_mock()

    def patch(self, patcher):  # also before setUp of the parent
        self.addCleanup(patcher.stop)
        return patcher.start()

    def show(self, *blocks):
        self.controller._on_result(AREA, list(blocks))
        self.app.processEvents()

    def picture(self):
        overlay = self.controller.inplace
        image = QImage(overlay.size(), QImage.Format.Format_ARGB32)
        image.fill(0)
        painter = QPainter(image)
        overlay.render(painter, QPoint())
        painter.end()
        return np.array(image.constBits().asarray(image.sizeInBytes()), np.uint8)

    def loop(self):
        """The part of Moji that watches the keyboard, connected as in main.py."""
        shared = SharedState()
        loop = InputLoop(shared)
        loop.on_peek = self.controller.peek_changed.emit
        self.addCleanup(setattr, config, "peeking", False)
        return shared, loop

    def until(self, what, seconds=3):
        end = time.perf_counter() + seconds
        while time.perf_counter() < end:
            self.app.processEvents()
            if what():
                return True
            time.sleep(0.005)
        return False

    # The original and back

    def test_holding_shows_the_original_and_letting_go_brings_the_same_translation_back_at_once(self):
        _, loop = self.loop()
        overlay = self.controller.inplace
        self.show(translation(), translation("終わり", "The end", 0.5, 0.6))
        before, place = self.picture(), overlay.geometry()
        self.assertTrue(before.any())
        for _ in range(3):
            self.held = True
            loop._check_peek()
            self.assertFalse(overlay.isVisible())
            self.held = False
            started = time.perf_counter()
            loop._check_peek()
            self.assertTrue(overlay.isVisible())
            self.assertLess(time.perf_counter() - started, 0.1)
            self.assertEqual(overlay.geometry(), place)
            self.assertTrue((self.picture() == before).all(), "it looks different")
        self.controller.worker.reset.assert_not_called()  # nothing is read or translated again

    def test_it_stays_away_while_the_text_changes_and_is_right_afterwards(self):
        _, loop = self.loop()
        self.show(translation())
        self.held = True
        loop._check_peek()
        self.show(translation(), translation("終わり", "The end", 0.5, 0.6))
        self.assertFalse(self.controller.inplace.isVisible())
        self.held = False
        loop._check_peek()
        self.assertTrue(self.controller.inplace.isVisible())
        self.assertEqual([b.translated for b in self.controller.inplace.blocks], ["I study", "The end"])
        self.held = True
        loop._check_peek()
        self.show()  # the text is gone
        self.held = False
        loop._check_peek()
        self.assertFalse(self.controller.inplace.isVisible())

    def test_turning_translate_off_or_pausing_meanwhile(self):
        for name in ("translate_enabled", "is_enabled"):
            with self.subTest(name):
                _, loop = self.loop()
                self.show(translation())
                self.held = True
                loop._check_peek()
                if name == "translate_enabled":
                    self.controller.set_translating(False)
                else:
                    self.tray.toggle_enabled_state()
                    self.controller.pause_changed()
                loop._check_peek()
                self.assertFalse(config.peeking)
                self.assertFalse(self.controller.inplace.isVisible())
                config.translate_enabled = config.is_enabled = True

    # Words

    def test_words_of_the_original_can_be_looked_up_only_meanwhile(self):
        shared, loop = self.loop()
        self.screens.shared_state, self.screens.input_loop = shared, loop
        self.addCleanup(self.stop, shared)
        shot = SimpleNamespace(size=(800, 300), raw=b"1", bgra=bytes(800 * 300 * 4))
        sct = screenmanager.mss.mss.return_value.__enter__.return_value
        sct.grab.side_effect = lambda area: self.grabbed.append(dict(area)) or shot
        popup = Popup(shared, loop)
        self.addCleanup(popup.hide)
        self.addCleanup(popup.timer.stop)
        with mock.patch.object(Lookup, "__init__", lambda s, *a: None):
            lookup = Lookup()
        threading.Thread.__init__(lookup, daemon=True)
        lookup.shared_state, lookup.popup_window, lookup.last_hit_result = shared, popup, None
        lookup.lookup = lambda text: self.looked_up.append(text) or [self.word()]
        words = [Word("勉強", "", BoundingBox(0.2, 0.26, 0.1, 0.12)), Word("する", "", BoundingBox(0.3, 0.26, 0.1, 0.12))]
        found = [Paragraph("勉強する", words, BoundingBox(0.25, 0.26, 0.2, 0.12), False)]

        def read():
            while shared.running:
                picture = shared.ocr_queue.get()
                if picture is not None and shared.running:
                    shared.hit_scan_queue.put(ScreenText(found, picture, mock.Mock(), threading.Lock()))
        self.show(translation())
        for thread in (loop, self.screens, HitScanner(shared, loop, self.screens), lookup, threading.Thread(target=read, daemon=True)):
            thread.start()
        self.assertFalse(self.until(lambda: self.looked_up or self.grabbed or popup.isVisible(), 0.4))
        self.held = True
        self.assertTrue(self.until(popup.isVisible), "no meaning came up")
        self.assertEqual(self.looked_up, ["勉強する"])
        self.assertEqual(self.grabbed[0], AREA)  # where the translations are, whatever area Lookup itself uses
        self.assertIn(int(popup.winId()), open_windows.see_through)  # or it would cover the text for translate mode
        self.held = False
        self.assertTrue(self.until(lambda: not popup.isVisible() and self.controller.inplace.isVisible()))
        count = len(self.looked_up)
        self.mouse = (340, 278)
        self.assertFalse(self.until(lambda: len(self.looked_up) > count or popup.isVisible(), 0.4))

    @staticmethod
    def word():
        return DictionaryEntry(**{f: v for f, v in dict(id=1, written_form="勉強", reading="べんきょう", senses=[dict(glosses=["study"], pos=["n"])],
                                                        freq=1, deconjugation_process=(), match_len=2, priority=1.0).items()
                                  if f in DictionaryEntry.__dataclass_fields__})

    @staticmethod
    def stop(shared):
        shared.running = False
        shared.screenshot_trigger_event.set()
        for queue in (shared.ocr_queue, shared.hit_scan_queue, shared.lookup_queue):
            queue.put(None)
        time.sleep(0.05)

    # Finding it

    def test_works_without_changing_a_setting_and_is_explained(self):
        self.assertTrue(config.peek_key)
        key = config.peek_key.title()
        self.assertIn(key, self.control.bar.translate.toolTip())
        first = guide.Guide(self.controller)
        self.addCleanup(first.deleteLater)
        from PyQt6.QtWidgets import QLabel
        self.assertTrue(any(key in label.text() for label in first.findChildren(QLabel)))

    def test_the_key_can_be_chosen_and_turned_off(self):
        dialog = SettingsDialog(mock.MagicMock(available_providers={}), mock.MagicMock(), mock.MagicMock(), mock.MagicMock(), self.tray,
                                translate_controller=self.controller)
        self.addCleanup(dialog.deleteLater)
        for name in ("Alt", "Off"):
            dialog.peek_key_combo.setCurrentText(name)
            dialog.save_and_accept()
            self.assertEqual(config.peek_key, PEEK_KEYS[name][0])
        self.restart()
        self.assertEqual(config.peek_key, "")
        self.assertNotIn("Hold", self.control.bar.translate.toolTip())


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class TestKey(unittest.TestCase):
    def test_asks_windows_for_the_chosen_key(self):
        import ctypes
        asked = []
        with mock.patch.object(ctypes.windll.user32, "GetAsyncKeyState", lambda number: asked.append(number) or 0x8000):
            for key, number in PEEK_KEYS.values():
                with mock.patch.object(config, "peek_key", key):
                    self.assertEqual(input_module.PeekKey().is_held(), bool(key))
        self.assertEqual(asked, [n for _, n in PEEK_KEYS.values() if n])


if __name__ == "__main__":
    unittest.main()
