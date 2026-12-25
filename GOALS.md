# Goals

**One app that translates anything on screen (games, visual novels, manga, shows, apps) from Japanese, Chinese and Korean. It feels instant, never flickers, blends in, and is easy for someone who has never used a tool like this.**

Work goes on until the separate reviewer gives **90 of 100 points**. The graph with every step is `dist/results.html`.

## Scorecard

<!-- scorecard: written by python -m tests.goals -->
**The reviewer's grade (this is the one that counts): 45.4 of 100**, 2026-12-25, commit `a2de7e2`

**Measured last: 87.2 of 100**, 2026-12-25, commit `bd44a2b`

| Goal | Points | Measured | Reviewer | Evidence |
|---|---|---|---|---|
| **Speed** | **25** | **23.9** | **7.4** |  |
| New subtitles and dialogue in a region in under 0.4 s | 7 | 6.3 | 1.0 | 19 of 21 in time, median 0.28 s, longest 0.57 s |
| New subtitles and dialogue in Full Screen in under 0.6 s | 6 | 5.6 | 2.4 | 29 of 31 in time, median 0.46 s, longest 0.83 s |
| Under heavy graphics load: a menu's first translation in 1 s | 4 | 4.0 | 1.6 | 4 of 4 in time, median 0.90 s, longest 0.92 s. The pretend game ran at 60 pictures per second |
| Under heavy graphics load: the whole menu in 2 s | 4 | 4.0 | 2.4 | 72 of 72 in time, median 1.01 s, longest 1.48 s. The pretend game ran at 60 pictures per second |
| Under heavy graphics load: a menu seen before in 0.3 s | 4 | 4.0 | 0.0 | 72 of 72 in time, median 0.13 s, longest 0.15 s. The pretend game ran at 60 pictures per second |
| **Steadiness** | **20** | **20** | **11.7** |  |
| Animated menu with 36 labels: nothing flickers, disappears or stays behind | 4 | 4.0 | 0.0 | no problem, 108 texts |
| Video and subtitles: the same | 4 | 4.0 | 1.9 | no problem, 24 texts |
| Scrolling: the same | 4 | 4.0 | 4.0 | no problem, 20 texts |
| A window that is moved: the same | 4 | 4.0 | 1.8 | no problem, 18 texts |
| A window on top, and other tabs: the same | 4 | 4.0 | 4.0 | no problem, 50 texts |
| **Accuracy** | **15** | **9.7** | **14.3** |  |
| Text is read exactly right (137 fixed lines) | 5 | 4.9 | 4.9 | 134 of 137 lines read exactly right |
| Translations say the right thing (the same lines) | 10 | 4.8 | 9.4 | 133 of 137 lines translated right. WORSE than the 134 at the start |
| **Ease of use** | **15** | **12.9** | **3.4** |  |
| A new user starts translating in two clicks | 5 | 5.0 | 2.5 | 2 of 2 tests pass |
| A newcomer understands every label | 3 |  | 0.9 | The bar is clear, with good tooltips. In Settings a newcomer won't understand: OCR Engine, Chrome Screen AI (Local), Show Deconjugation, Show Usage Tags, Show Frequency Rank, Show Components, Nazeka, Yomitan Style, Headword Size, Background Opacity 245, Google Lens Compression, Max Lookup Length, Magpie Compatibility, Continuous Scanning, Scan Interval, Translation Engine, Capture Area, Overlay Font Size, Refresh Interval, Toggle Hotkey (toggles what?), Mode Cycle Hotkey, Mode Indicator, Local AI Address, qwen2.5:7b. Usage Tags, Frequency Rank, Components and Toggle Hotkey have no (i) help either. |
| A short first-time guide | 3 | 3.0 | 0.0 | 9 of 9 tests pass |
| Presets for Game, Subtitles, Manga and Reading | 4 | 4.0 | 0.0 | 5 of 5 tests pass |
| **Look** | **10** | **6.1** | **5.6** |  |
| Translations match the screen around them | 4 |  | 2.0 | On plain pages and solid panels a stranger wouldn't notice (screen-1.png, game-1.png). Over moving pictures nearly every label has a visible blurry box in old background colors (many_labels-1.png, my menu-2.png). Sizes and outlines differ within one menu: 'Language Settings' is much smaller and has no outline (menu-1.png), and one white label came out grey (my many_labels-1.png). |
| Translations are always readable | 3 | 3.0 | 2.5 | 226 translations: 0 with weak contrast, 0 too small, 0 on top of another one |
| Settings and bar are clean and modern in every theme at 100%, 125% and 150% | 3 |  | 1.1 | Tidy and modern, nothing cut off. But look.json finds weak contrast of button text: Dark 3.2, OLED Dark 3.2, Sumi 3.4, Sakura 4.3, so half at most. The link on the About page is almost invisible in Light (1.3) and just as pale in Sakura, the opacity slider's round handle is clipped, and the bar's small icon is a blur. |
| **Features** | **10** | **9.6** | **0** |  |
| The bar can be dragged anywhere and remembers its place | 2 | 2.0 | 0.0 | 10 of 10 tests pass |
| Bar opacity from 10% to 100% | 1 | 0.8 | 0.0 | 3 of 4 tests pass |
| Follow one window | 2.5 | 2.5 | 0.0 | 15 of 15 tests pass |
| Hold a key to see the original and look up Japanese words | 2.5 | 2.5 | 0.0 | 7 of 7 tests pass |
| New icon: 文 in four corner brackets, clear at 16 pixels | 2 | 1.8 | 0.0 | 10 of 11 tests pass |
| **Reliability** | **5** | **5** | **3** |  |
| All tests pass | 2 | 2.0 | 2.0 | 368 tests, all pass |
| Moji starts, and nothing crashes or logs an error | 1 | 1.0 | 1.0 | Moji starts and logs no error |
| Memory stays steady for an hour | 2 | 2.0 | 0.0 | 60 minutes, 1192 translations: Moji +11 MB, translator +21 MB. From older code: run it again before a review |

**The biggest problems that the reviewer found**

1. Large animated menus are unusable: with 36 glowing labels, translations vanish and come back all the time, for up to several seconds. 290 flickers and 172 changes in 24 seconds with the fixed texts, 264 and 135 with mine, and 7 of my labels were never translated (many_labels).
2. Everything that should make it easy is missing: no first-time guide, no presets, no draggable bar, no bar opacity, no following of one window, no key to see the original, and no new icon. That is 17 points without anything to grade.
3. Subtitles come too late: only 3 or 4 of 21 lines in a region are translated within 0.4 s, usually after about 0.5 s and at worst after 1 s. In Full Screen, 11 to 14 of 31 of my lines were in time, and a page of links needs 1.0 to 1.5 s.
4. While a game is running, menus that were already translated start again from zero: 0.7 to 1 s instead of 0.3 s, never once in time in 216 labels. New menus need up to 4 to 8 s for the last label, and in one of my runs 7 labels never came.
5. Over moving pictures the translations don't blend in: blurry boxes in old background colors stay behind the text, and size, outline and even color differ within one menu ('Language Settings' in menu-1.png, the grey 'Challenge to a duel' in my many_labels-1.png).
6. Someone new who picks Full Screen and then Translate is asked to draw a region, because Lookup and Translate each remember their own area. The bar doesn't explain that.
7. Settings is written for experts: about 24 labels such as Deconjugation, Magpie Compatibility, Mode Cycle Hotkey, Usage Tags, Max Lookup Length or 'Background Opacity 245' mean nothing to a newcomer.
8. Short game words without a sentence around them can be translated wrongly: つづきから became 'Continue from the beginning', はずす became 'miss' instead of 'Unequip', and 걔 (he or she) was read as 'dog'. In manga, a word that is split over two columns can leave a scrap such as 'We've been found. Ta'.
9. The translator's memory creeps up: +43 MB in my hour, above the limit of 30 MB. It leveled off, so it is a small problem, but the goal isn't reached reliably.
10. Weak contrast in Settings: white text on the accent color has only 3.2 in Dark and OLED Dark and 3.4 in Sumi, and the link on the About page is practically invisible in the light themes (1.3).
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

**A menu's first translation in 1 s, next to a demanding game.** Measured on the RTX 4070 SUPER with Balanced: 1.04 to 1.18 s (it was 1.8 s). The time goes to: noticing and reading the menu 0.28 s, the translator 0.65 to 0.8 s, showing it 0.05 s. The translator makes an answer in steps, one for each part of a word and one for the end, and each step waits for the game's pictures: 0.21 s, although it takes 0.015 s without a game. Even two words need three steps, so labels of two words can't be there much sooner than 1.0 s. Shorter ones can.

- Helped: 24 texts at a time, smaller portions (`-b 512`), the shortest labels first, starting while the colors are still being worked out, no earlier lines in the request.
- Didn't help: other sizes of the portions (192 to 2048), the engine's own settings for how it hands work to the card, drawing and looking less often, less context (it made labels wrong: "Heart rate" for a critical hit).
- Not acceptable: giving the translator a higher priority than the game. It was twice as fast, but the game dropped to half its frame rate.

**A menu of 18 labels in 2 s, next to a demanding game.** 90 to 95% are in time. The rest are whole sentences of 10 to 12 steps, for the reason above.
