# Goals

**One app that translates anything on screen (games, visual novels, manga, shows, apps) from Japanese, Chinese and Korean. It feels instant, never flickers, blends in, and is easy for someone who has never used a tool like this.**

Work goes on until the separate reviewer gives **90 of 100 points**. The graph with every step is `dist/results.html`.

## Scorecard

<!-- scorecard: written by python -m tests.goals -->
<!-- end of the scorecard -->

## How to measure

In a normal PowerShell window, from this folder:

```powershell
venv\Scripts\python -m tests.goals
```

It takes about 8 minutes. A test window opens on the second screen. Nothing may cover it, and nothing else heavy should run (no game, no video editing). It never uses the mouse, the keyboard or the real settings. `--hour` adds the one-hour memory run. `--help` shows the rest.

- The points come from `tests/goals/score.py`, and the history is in `tests/goals/history.json`.
- The translator is always the real Balanced model, on the PC with the RTX 4070 SUPER. Scores from another PC can't be compared.
- Only the reviewer can give points for goals that need a pair of eyes. Until then they count as 0. The reviewer may also lower a measured score, but never raise one.
- **No evidence, no points.** What isn't built or couldn't be measured gets 0.

## How each goal is measured

### Speed, 25

Points = share of texts that are in time. A text that never gets a translation is not in time.

| Goal | How |
|---|---|
| Region, under 0.4 s (7) | From the moment a line is complete on the screen until its translation is there. Subtitles in three languages, captions that grow, and typed dialogue |
| Full Screen, under 0.6 s (6) | The same for full-screen subtitles in three languages, a dialogue box, and a page with a video |
| Heavy graphics load (4 + 4 + 4) | A full-screen menu with 18 labels while a pretend game (`load.py`) keeps the card about 70% busy at 60 pictures per second and holds 6 GB. First label of a new menu in 1 s, every label in 2 s, every label of a menu seen before in 0.3 s |

### Steadiness, 20

Five situations with 4 points each: an animated menu with 36 labels, video with subtitles, scrolling, a window that is moved, and a window or tab on top. Full points need 0 flickers, changes, leftovers and missing translations. **With even one problem there are 2 points at most**, less the more there are.

### Accuracy, 15

137 fixed lines (`lines.py`) from games, stories, subtitles, websites and manga are drawn as pictures, read by the real OCR and translated.

- Reading (5): the text was read exactly right.
- Translation (10): the parts of the meaning that matter are there. The check looks for words, so the reviewer also reads the translations.
- Fewer right lines than in the first measurement halves the points.

### Ease of use, 15

| Goal | How |
|---|---|
| Two clicks (5) | `features/two_clicks.py`: with new settings, for a region and for Full Screen. Drawing the box counts as a click |
| Clear labels (3) | The reviewer reads every label in the pictures as someone who doesn't know the words OCR, overlay or engine |
| First-time guide (3), presets (4) | Tests in `features/`, see below |

### Look, 10

| Goal | How |
|---|---|
| Matches the screen (4) | The reviewer compares translations with the text around them: size, color, weight, place, background |
| Always readable (3) | Every translation that is shown: contrast of 4.5 or more, at least 12 pixels, not on top of another one. With even one problem 1.5 points at most |
| Clean settings and bar (3) | The reviewer looks at pictures of every page in all six themes at 100%, 125% and 150%. Cut-off text or weak contrast that `pictures.py` finds costs at least half |

### Features, 10, and the parts of Ease of use that must be built

Each has a test file in `tests/goals/features/`. Without the file it isn't built. Points = share of its tests that pass. The tests use the real windows with fresh settings, start each path the way a user would, and must show **all** of the following. The reviewer checks that they do.

| File | Must show |
|---|---|
| `guide.py` | It opens by itself on the first start and never again. A few short steps that can be skipped, and it can be opened again from Settings. It ends with Moji ready to translate |
| `presets.py` | Game, Subtitles, Manga and Reading can be chosen in one click, each really changes what suits that use, the chosen one is visible, and the user's own changes aren't lost without warning |
| `bar_drag.py` | The bar can be dragged anywhere on any monitor, snaps gently to edges and never leaves the screen. It is in the same place after a restart, also with two monitors and at 100%, 125% and 150%, and comes back when its monitor is gone. A double click on its icon resets it. Hidden, its tab is at the nearest edge. It never takes focus and never shows up in Moji's own scans |
| `bar_opacity.py` | A slider from 10% to 100% with a live preview. Full brightness while the mouse is over the bar |
| `follow_window.py` | One window can be chosen. Only it is translated, also after it is moved or resized. Minimized, covered and closed windows are handled |
| `peek.py` | Holding a key shows the original, letting go brings the translation back at once and unchanged. Meanwhile Japanese words can be looked up |
| `icon.py` | 文 inside four corner brackets, everywhere Moji shows an icon. Clear at 16 pixels on light and dark, with a paused version. It must not look like Google Translate's icon |

### Reliability, 5

- All tests pass (2).
- The whole app starts, and nothing in the measurement logs an error (1).
- One hour of translating without a break (2): after 10 minutes of warm-up, neither Moji nor the translator grows by more than 30 MB, and it is still translating at the end. The result must come from the code that is reviewed.

## More that the user decided

- **Speed:** load the model when Translate is turned on, and free its memory after Moji was paused for a while. If a game and the model fight for the graphics card, say so and offer a lighter model. Never switch without asking. Remember short menu translations on this PC, and let users clear them. If a target can't be met, find out what the limit is and write it down.
- **Steadiness:** a translation stays until a new reading proves that its text is gone. Old and new are swapped in one step. It still goes at once when a window covers it, the page scrolls or the menu changes.
- A problem report with the log and timings. No screenshots unless the user agrees.
- Free Google is never used for whole-screen translation. Everything must work without a key. See "Product decisions" in `CLAUDE.md`.

## Rules

- Never loosen a target, remove a test, a scene or a line, or change the load.
- Never write code in Moji that recognizes the test windows, texts or pictures.
- A test may be corrected only if it is really wrong. That is a commit of its own that says why, and the score is measured again.
- The reviewer uses new texts and scenes each time.
- Never use the real mouse, the real settings or the user's games.
- Work stays on its branch. Never merge into `main` or publish a release.

## Tried and given up for now

After three failed tries: what was tried, what came out, and what the limit seems to be.

Nothing yet.
