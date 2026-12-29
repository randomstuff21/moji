# Tests that were changed for v0.3.0

`docs/V0.3-PLAN.md` allows changing a test only if it demands one of three things: the overlay above all windows, old translations
that wait on a changed page, or the Game preset on the whole screen. This is every such change. No other test, limit or target was
loosened.

## `tests/goals/features/presets.py`, `test_each_suits_its_use`

**Why:** the Game preset on the whole screen.

- Old: `self.assertTrue(area and config.translate_area != "region")`, any area that isn't a drawn box, so a whole screen.
- New: `self.assertEqual((config.translate_area, area), ("window", GAME_AREA))`, exactly the window of the game. The test pretends that
  one game is open. That is stricter: only one answer is right now.
