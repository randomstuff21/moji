import tests  # first: a temporary settings folder, and hands off the mouse

import copy
import re
import unittest
from types import SimpleNamespace
from unittest import mock

from PyQt6.QtWidgets import QApplication

from meikipop.config.config import config
from meikipop.dictionary.lookup import DictionaryEntry, KanjiEntry
from meikipop.gui.popup import Popup

_APP = QApplication.instance() or QApplication([])

# Fixed values, so the user's own settings can't change the results.
SETTINGS = {
    "popup_layout": "yomitan", "compact_mode": False, "show_all_glosses": True,
    "show_examples": True, "show_components": True, "show_pos": False, "show_tags": False,
    "show_frequency": False, "show_deconjugation": False,
    "font_size_definitions": 14, "font_size_header": 18,
}


def word(rank, senses):
    return DictionaryEntry(
        id=rank, written_form=f"WORD{rank}", reading="", freq=1, deconjugation_process=(),
        senses=[{"pos": ["n"], "tags": [], "glosses": [f"def{rank}x{i}."]} for i in range(senses)])


def kanji(examples=1):
    return KanjiEntry(character="KANJIBOX", meanings=["hang"], readings=["ka"], components=[],
                      examples=[{"w": "word", "r": "reading", "m": "a fairly long meaning " * 3}] * examples)


class TestPopupTrimming(unittest.TestCase):
    def setUp(self):
        saved = {name: getattr(config, name) for name in SETTINGS}
        self.addCleanup(lambda: [setattr(config, k, v) for k, v in saved.items()])
        for name, value in SETTINGS.items():
            setattr(config, name, value)
        self.popup = Popup(SimpleNamespace(), SimpleNamespace(is_virtual_hotkey_down=lambda: False))
        self.popup.timer.stop()
        self.addCleanup(self.popup.deleteLater)
        self.popup._calibrate_empirically()

    def each_layout(self):
        for layout, compact in (("yomitan", False), ("classic", False), ("classic", True)):
            with self.subTest(layout=layout, compact=compact):
                config.popup_layout, config.compact_mode = layout, compact
                yield

    def height(self, entries, hidden=0):
        return self.popup._calculate_content_and_size_char_count(entries, hidden)[1].height()

    @staticmethod
    def definitions(html):
        return re.findall(r"def\d+x\d+\.", html)

    @staticmethod
    def hidden(html):
        match = re.search(r"\+(\d+) more", html)
        return int(match.group(1)) if match else 0

    def test_content_that_fits_is_unchanged(self):
        for _ in self.each_layout():
            entries = [word(0, 2), kanji()]
            full = self.popup._calculate_content_and_size_char_count(entries)
            self.assertEqual(self.popup._fit_content_to_height(entries, full[1].height()), full)
            self.assertNotIn("more", full[0])

    def test_lowest_ranked_definitions_go_first(self):
        for _ in self.each_layout():
            entries = [word(rank, 4) for rank in range(8)]
            everything = [f"def{r}x{i}." for r in range(8) for i in range(4)]
            limit = self.height(entries) // 2
            html, size = self.popup._fit_content_to_height(entries, limit)
            shown = self.definitions(html)
            self.assertLessEqual(size.height(), limit)
            self.assertGreater(len(shown), 1)
            self.assertEqual(shown, everything[:len(shown)])
            self.assertEqual(self.hidden(html), len(everything) - len(shown))
            # an entry with no definitions left loses its word too
            words = set(re.findall(r"WORD\d", html))
            self.assertEqual(words, {f"WORD{d[3]}" for d in shown})
            # one more definition would not have fitted
            one_more = self.popup._keep_definitions(entries, len(shown) + 1)
            self.assertGreater(self.height(one_more, self.hidden(html) - 1), limit)

    def test_kanji_box_stays_when_it_fits_beside_the_first_definition(self):
        for _ in self.each_layout():
            entries = [word(rank, 4) for rank in range(8)] + [kanji()]
            limit = self.height([word(0, 1), kanji()], 31)
            html, size = self.popup._fit_content_to_height(entries, limit)
            self.assertIn("KANJIBOX", html)
            self.assertIn("def0x0.", html)
            self.assertLessEqual(size.height(), limit)

    def test_kanji_box_is_dropped_and_counted_when_it_does_not_fit(self):
        for _ in self.each_layout():
            entries = [word(0, 3), kanji(examples=60)]
            limit = self.height([word(0, 3)], 1)
            html, size = self.popup._fit_content_to_height(entries, limit)
            self.assertNotIn("KANJIBOX", html)
            self.assertEqual(self.definitions(html), ["def0x0.", "def0x1.", "def0x2."])
            self.assertEqual(self.hidden(html), 1)
            self.assertLessEqual(size.height(), limit)

    def test_top_word_and_first_definition_always_stay(self):
        for _ in self.each_layout():
            html, size = self.popup._fit_content_to_height([word(0, 3), word(1, 3), kanji()], 1)
            self.assertIn("WORD0", html)
            self.assertEqual(self.definitions(html), ["def0x0."])
            self.assertEqual(self.hidden(html), 6)
            # shown in full rather than cut off
            self.assertEqual(size.height(), self.height([word(0, 1)], 6))

    def test_count_includes_definitions_past_the_yomitan_limit(self):
        entries = [word(0, 14), word(1, 2)]
        html, _ = self.popup._fit_content_to_height(entries, self.height(entries) - 1)
        self.assertEqual(self.hidden(html), 16 - len(self.definitions(html)))

    def test_cached_entries_are_not_changed(self):
        for _ in self.each_layout():
            entries = [word(rank, 4) for rank in range(8)] + [kanji()]
            before = copy.deepcopy(entries)
            self.popup._fit_content_to_height(entries, 150)
            self.assertEqual(entries, before)

    def test_limit_is_45_percent_of_the_cursor_screen(self):
        screen = mock.Mock()
        screen.geometry.return_value.height.return_value = 1000
        with mock.patch("meikipop.gui.popup.QApplication.screenAt", return_value=screen):
            self.assertEqual(self.popup._max_popup_height(), 450)

    def test_same_word_is_refitted_on_a_screen_of_another_size(self):
        self.popup.set_latest_data([word(rank, 4) for rank in range(8)])
        for limit in (500, 250):
            with mock.patch.object(self.popup, "_max_popup_height", return_value=limit):
                self.popup.process_latest_data_loop()
            self.assertLessEqual(self.popup.height(), limit)


if __name__ == "__main__":
    unittest.main()
