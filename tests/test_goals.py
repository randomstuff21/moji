"""The scorecard (tests/goals): points must be earned, and a review needs evidence. Nothing is measured or shown."""
import tests  # first: a temporary settings folder, and hands off the mouse

import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

from tests.goals import __main__ as command, page, score
from tests.goals.lines import COUNT, GROUPS
from tests.on_screen.check import readable
from tests.on_screen.measure import Drawn, Item


def scene(name, delays=(), missing=(), texts=10, **counts):
    return dict(scene=name, delays=[(text, t, s, "whole text") for text, t, s in delays], found=[("missing", t, 2.0, text) for text, t in missing],
                texts=texts, doubts=[], readable=[], **{**dict(flickers=0, changed=0, left_behind=0, missing=0), **counts})


def entry(points=1.0, kind="measured"):
    items = {i: dict(points=min(points, g.points), why="because") for i, g in score.ITEMS.items()}
    by, total = score.totals(items)
    return dict(kind=kind, time="2026-01-01T10:00", commit="abc", change="a | <b>", items=items, categories=by, total=total, problems=["slow"])


class TestScore(unittest.TestCase):
    def test_points_of_the_user(self):
        wanted = dict(speed=25, steady=20, accuracy=15, ease=15, look=10, features=10, reliable=5)
        self.assertEqual({c: sum(g.points for g in score.ITEMS.values() if g.category == c) for c in score.CATEGORIES}, wanted)
        self.assertGreaterEqual(COUNT, 100)
        self.assertEqual({(g[0], g[1]) for g in GROUPS if g[1] == "manga"}, {("ja", "manga"), ("zh", "manga")})

    def test_a_text_that_never_came_is_not_in_time(self):
        results = [scene("subtitles", [("a", 1, 0.2), ("b", 2, 0.5)], [("c", 3)]), scene("game", [("menu", 1, 9), ("talk", 1, 0.1)])]
        points, why = score.speed(results, ["talk"])["speed_region"]
        self.assertAlmostEqual(points, 7 * 2 / 4)
        self.assertIn("1 never came", why)
        self.assertEqual(score.speed(results, [])["speed_full"][0], 0)  # nothing measured, no points

    def test_a_line_that_is_written_counts_from_its_last_letter(self):
        r = scene("game", [("talk", 2, 0.3)])
        r["delays"].append(("talk", 1, 1.4, "first words"))
        self.assertEqual(score.speed([r], ["talk"])["speed_region"][0], 7)

    def test_menu_under_load(self):
        pages = [("a", 1.0, 0.9), ("b", 1.0, 3.0), ("c", 10.0, 1.5), ("d", 10.0, 1.9), ("a", 19.0, 0.2), ("c", 23.0, 0.4)]
        found = score.under_load([scene("menu", pages, [("e", 10.0)])], 60)
        self.assertEqual([found[f"speed_load_{k}"][0] for k in ("first", "all", "seen")], [2.0, 4 * 3 / 5, 2.0])

    def test_one_flicker_costs_half(self):
        found = score.steadiness([scene("scrolling"), scene("covered", texts=100, flickers=1), scene("many_labels", texts=5, changed=50)])
        self.assertEqual(found["steady_scroll"][0], 4)
        self.assertAlmostEqual(found["steady_cover"][0], 2 * 0.99)
        self.assertEqual(found["steady_menu"][0], 0)
        self.assertEqual(found["steady_move"][0], 0)  # wasn't measured

    def test_accuracy_must_not_get_worse(self):
        lines = [dict(read_right=True, says_it=n > 0) for n in range(10)]
        self.assertEqual(score.accuracy(lines)["translation"][0], 9)
        self.assertEqual(score.accuracy(lines, dict(read_right=10, says_it=10))["translation"][0], 4.5)

    def test_what_is_not_built_or_skipped_gets_nothing(self):
        found = score.features({"icon": (1, 2)})
        self.assertEqual((found["icon"][0], found["peek"]), (1.0, (0.0, "not built")))
        self.assertEqual(command.passed("Ran 4 tests in 1s\n\nOK (skipped=3)"), (1, 4))
        self.assertEqual(command.passed("FAIL: test_a (x.T.test_a) (n=1)\nFAIL: test_a (x.T.test_a) (n=2)\nRan 3 tests in 1s\n\nFAILED (failures=2)"), (2, 3))
        self.assertEqual(command.passed("Traceback: it crashed"), (0, 1))

    def test_readable_text(self):
        def look(behind, outline, second=False):
            screen, picture = np.zeros((100, 300, 4), np.uint8), np.zeros((100, 300, 4), np.uint8)
            screen[..., :3] = behind
            letters = cv2.putText(np.zeros((100, 300), np.uint8), "Hello there", (20, 60), cv2.FONT_HERSHEY_SIMPLEX, 1, 255, 2) > 127
            if outline:
                picture[cv2.dilate(letters.astype(np.uint8), np.ones((7, 7), np.uint8)) > 0] = 0, 0, 0, 255
            picture[letters] = 255
            item = Item("a", "Hello there", 28, (255, 255, 255), (10, 30, 220, 75), (10, 30, 220, 75))
            items = [item, Item("b", "Other", 28, (255, 255, 255), (15, 35, 200, 70), (15, 35, 200, 70))] if second else [item]
            return readable([Drawn(0, items, picture, screen)])[0]
        self.assertGreater(look(220, True)[1], 15)   # an outline makes it readable on anything
        self.assertLess(look(220, False)[1], 2)
        self.assertGreater(look(30, False)[1], 10)
        self.assertEqual([look(30, False)[3], look(30, False, second=True)[3]], [False, True])

    def test_a_short_memory_run_gets_nothing(self):
        run = dict(minutes=5, translations=9, moji_growth=0, model_growth=0, steady=True, code="x")
        self.assertEqual(score.memory(run, "x")["memory"][0], 0)
        self.assertEqual(score.memory({**run, "minutes": 60.1}, "x")["memory"][0], 2)

    def test_a_review_needs_evidence_and_no_more_points_than_measured(self):
        measured = [entry(1.0)]
        good = dict(problems=["x"], items={i: dict(points=0, evidence="looked at bar-125.png") for i in score.ITEMS})
        self.assertEqual(set(score.check_review(good, measured)), set(score.ITEMS))
        good["items"]["labels"]["points"] = 3  # only the reviewer can say
        score.check_review(good, measured)
        for change in (dict(speed_region=dict(points=2, evidence="it felt fast to me")), dict(labels=dict(points=1, evidence=""))):
            with self.assertRaises(SystemExit):
                score.check_review({**good, "items": {**good["items"], **change}}, measured)
        with self.assertRaises(SystemExit):
            score.check_review({**good, "problems": []}, measured)

    def test_the_page_and_the_table(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(score, "GOALS", Path(folder) / "GOALS.md"), \
                mock.patch.object(page, "RESULTS", Path(folder) / "dist" / "results.html"):
            score.GOALS.write_text(f"by hand\n{page.START}\nold\n{page.END}\nalso by hand", encoding="utf-8")
            page.write([])
            page.write([entry(), entry(0.5, "review")])
            text, html = score.GOALS.read_text(encoding="utf-8"), page.RESULTS.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("by hand") and text.endswith("also by hand") and "\nold\n" not in text)
        self.assertIn("1. slow", text)
        rows = re.findall(r"^\|.*\|$", text, re.M)
        self.assertEqual(len(rows), 2 + len(score.CATEGORIES) + len(score.ITEMS))
        self.assertEqual({row.count("|") for row in rows}, {6})
        self.assertNotIn("a | <b>", html)


if __name__ == "__main__":
    unittest.main()
