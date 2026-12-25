# Goals

**One app that translates anything on screen (games, visual novels, manga, shows, apps) from Japanese, Chinese and Korean. It feels instant, never flickers, blends in, and is easy for someone who has never used a tool like this.**

Work goes on until the separate reviewer gives **90 of 100 points**. The graph with every step is `dist/results.html`.

## Scorecard

<!-- scorecard: written by python -m tests.goals -->
**The reviewer's grade (this is the one that counts): 90.6 of 100**, 2026-12-25, commit `dce306f`

**Measured last: 93.0 of 100**, 2026-12-25, commit `dce306f`

| Goal | Points | Measured | Reviewer | Evidence |
|---|---|---|---|---|
| **Speed** | **25** | **23.3** | **22.9** |  |
| New subtitles and dialogue in a region in under 0.4 s | 7 | 5.7 | 5.7 | 17 of 21 in time, median 0.28 s, longest 0.56 s |
| New subtitles and dialogue in Full Screen in under 0.6 s | 6 | 5.6 | 5.2 | 29 of 31 in time, median 0.39 s, longest 0.76 s. Reviewer: Fixed run: 29 of 31 in time, median 0.39 s, longest 0.76 s. Late: the two lines of a window that opens. My own texts: 27 of 31 in time, median 0.42 s, longest 0.81 s. |
| Under heavy graphics load: a menu's first translation in 1 s | 4 | 4.0 | 4.0 | 4 of 4 in time, median 0.83 s, longest 0.84 s. The pretend game ran at 60 pictures per second |
| Under heavy graphics load: the whole menu in 2 s | 4 | 4.0 | 4.0 | 72 of 72 in time, median 1.14 s, longest 1.53 s. The pretend game ran at 60 pictures per second |
| Under heavy graphics load: a menu seen before in 0.3 s | 4 | 4.0 | 4.0 | 72 of 72 in time, median 0.11 s, longest 0.13 s. The pretend game ran at 60 pictures per second |
| **Steadiness** | **20** | **20** | **19.3** |  |
| Animated menu with 36 labels: nothing flickers, disappears or stays behind | 4 | 4.0 | 3.8 | no problem, 108 texts. Reviewer: No flicker, change, leftover or missing text in the fixed run or with my own 36 + 36 labels (108 texts each). Small deduction: on a new page the old labels stay until 1.2 s (median) to 1.7 s, so for a moment they stand on the wrong items. |
| Video and subtitles: the same | 4 | 4.0 | 4.0 | no problem, 24 texts |
| Scrolling: the same | 4 | 4.0 | 4.0 | no problem, 20 texts |
| A window that is moved: the same | 4 | 4.0 | 3.9 | no problem, 18 texts. Reviewer: No problem in 18 fixed texts, nor in my varied run (number 83). The smear over a window that only touches a line did not come up. Only one variation was tried, and the longest wait there was 0.89 s. |
| A window on top, and other tabs: the same | 4 | 4.0 | 3.6 | no problem, 50 texts. Reviewer: No problem in 50 fixed texts. My varied run reports 4 missing texts, but that is the test scene: it puts its own text back without the varied offset, and the translations were visible (fourth/cov.png). A white box in the shadow of the window stays behind 'Train fares will increase' while the window is open (same picture). |
| **Accuracy** | **15** | **14.7** | **14** |  |
| Text is read exactly right (137 fixed lines) | 5 | 4.9 | 4.8 | 134 of 137 lines read exactly right. Reviewer: 134 of 137 fixed lines and 32 of 32 of my own lines were read exactly right. Misread: the Korean word for 'he/she' as 'dog', and the edge of two manga lines. |
| Translations say the right thing (the same lines) | 10 | 9.8 | 9.2 | 134 of 137 lines translated right. Reviewer: Fixed: 134 of 137. My own: 32 of 32 by the word check, but I read them all: 'Let's hear your excuses from the police' (meant: at the station), 'Excuse me, Mr. President' (meant: with respect, I disagree) and 'You've shortened my life' are off. In the fixed lines: 'Miss' for unequip, 'out of stock' for delisted, 'Dogs have no sense of social cues', 'Are what you said yesterday still valid?', 'Due to heavy snow causing numerous domestic flight cancellations'. On the screen, headlines sound like orders: 'Host a lecture by a famous author'. |
| **Ease of use** | **15** | **14.2** | **13.8** |  |
| A new user starts translating in two clicks | 5 | 5.0 | 4.6 | 2 of 2 tests pass. Reviewer: 2 of 2 tests pass with a new user's settings, for a region and for Full Screen. They leave out the guide that opens on the first start: through it, it takes three clicks (Next, Next, Start), or Skip first. |
| A newcomer understands every label | 3 |  | 2.5 | Read every page in settings-light-100.png and the lists in settings_dialog.py. Nearly all is plain and has an (i). Still not clear to a newcomer: Text Reader with 'Chrome Screen AI', 'Meiki OCR', 'Mida + VOCR6', 'OWOCR'; 'I Use the Program Magpie', which is on although the user never said so; 'Special Cases'; 'Lookup' on the bar; 'Look Up Without Waiting' next to 'Keep Reading the Screen'; 'DeepL API Key' and 'Google Cloud API Key'; 'Only When the Mouse Moves' (what?). |
| A short first-time guide | 3 | 3.0 | 2.9 | 9 of 9 tests pass. Reviewer: 9 of 9 tests pass and show all that GOALS.md asks for. Three short, clean steps (guide-light-150.png). The last step is clear now. It does not say that a download of several GB may come before the first offline translation. |
| Presets for Game, Subtitles, Manga and Reading | 4 | 4.0 | 3.8 | 5 of 5 tests pass. Reviewer: 5 of 5 tests pass: one click, own changes are only replaced after a question, the chosen one is marked. After the guide they are only in Settings, not on the bar, and the tests check settings, not the effect on the screen. |
| **Look** | **10** | **7.9** | **8.4** |  |
| Translations match the screen around them | 4 |  | 2.9 | Pages, panels, subtitles and dialogue are nearly perfect (screen-1.png, game-1.png, moving_window-1.png), and the banner, table and ticker of my own scene too (fourth/mine/custom-1.png). Faults there: 'Save' sits about 30 pixels left of the middle of its button while 'Back' and 'Next step' are centered, and 'Soy sauce' is indented under 'Onion'. Over a moving picture, blurry light boxes show behind most glowing labels, and labels in one row stand at different heights ('Continue', 'Achievements', 'Special Summon' in fixed/many_labels-1.png). In menu-1.png the last line is clearly smaller than its neighbors. |
| Translations are always readable | 3 | 3.0 | 2.9 | 190 translations: 0 with weak contrast, 0 too small, 0 on top of another one. Reviewer: 190 fixed translations: 0 with weak contrast, 0 too small, 0 on top of another one. I could read everything in my own pictures as well. The last label of the menu is squeezed to a clearly smaller size (menu-1.png). |
| Settings and bar are clean and modern in every theme at 100%, 125% and 150% | 3 |  | 2.6 | Looked at all six themes across 100%, 125% and 150%: tidy, modern, nothing cut off, no weak contrast in look.json. The bar's languages are easier to read now. Small faults: 'Recommended' stands twice next to Text Reader, Text Size is greyed out without a visible reason, long pages of similar switches, and the middle of the Translate page isn't in any picture. |
| **Features** | **10** | **10** | **9.2** |  |
| The bar can be dragged anywhere and remembers its place | 2 | 2.0 | 2.0 | 10 of 10 tests pass |
| Bar opacity from 10% to 100% | 1 | 1.0 | 0.9 | 4 of 4 tests pass. Reviewer: 4 of 4 tests pass: 10% to 100%, live preview, full brightness under the mouse. The mouse is pretended. |
| Follow one window | 2.5 | 2.5 | 2.3 | 15 of 15 tests pass. Reviewer: 15 of 15 tests pass: choosing, moving, resizing, minimized, covered and closed, and a real window of another program. A followed window with the real text reader and translator isn't shown anywhere. |
| Hold a key to see the original and look up Japanese words | 2.5 | 2.5 | 2.4 | 7 of 7 tests pass. Reviewer: 7 of 7 tests pass: the original while the key is held, the same picture back in under 0.1 s, and a word's meaning meanwhile. The key, the mouse and the text reader are pretended. |
| New icon: 文 in four corner brackets, clear at 16 pixels | 2 | 2.0 | 1.6 | 11 of 11 tests pass. Reviewer: 11 of 11 tests pass, and it is good from 32 pixels up. At 16 pixels the legs of the character melt into the lower brackets, so it looks like a small figure, and the pause badge hides one bracket (fourth/icon.png). |
| **Reliability** | **5** | **3** | **3** |  |
| All tests pass | 2 | 2.0 | 2.0 | 378 tests, all pass |
| Moji starts, and nothing crashes or logs an error | 1 | 1.0 | 1.0 | Moji starts and logs no error |
| Memory stays steady | 2 | 0.0 | 0.0 | 10 minutes, 404 translations: Moji +82 MB, translator +3 MB |

**The biggest problems that the reviewer found**

1. Moji's memory is not steady: in the 10-minute run of this code it grew by 82 MB after the warm-up (limit 30) and ended near 1.3 GB. The run is noisy, so it needs a second look: real growth, or a warm-up that isn't over after 5 minutes. The hour run of older code grew by 26 MB. Evidence: dist/goals/soak.json. Costs 2 points.
2. Over a moving picture, blurry light boxes show behind most glowing labels, so one sees that something was put on top, and labels in one row stand at slightly different heights. Evidence: fourth/fixed/many_labels-1.png.
3. Some translations are wrong or odd although the check accepts most of them: 'Miss' for unequip, 'out of stock' for a delisted item, 'Dogs have no sense of social cues' for 'he', 'Let's hear your excuses from the police' for 'at the station', and headlines as orders ('Host a lecture by a famous author'). Evidence: accuracy.json in fourth/fixed and fourth/mine.
4. The first line and finished live captions in a region are often later than 0.4 s (0.42 to 0.56 s): 4 of 21 in the fixed run. Evidence: fourth/fixed/scenes.json.
5. A label on a button can sit off the middle while its neighbors are centered: 'Save' is about 30 pixels too far left. A line in a list can also be indented ('Soy sauce'). Evidence: fourth/mine/custom-1.png.
6. A big animated menu shows the old page's labels on the new items for 1.2 to 1.7 s when the page is new. Evidence: many_labels in fourth/fixed/scenes.json.
7. When a window opens above a translated line, its soft shadow is cut by a plain white box around the translation. Evidence: fourth/cov.png.
8. Some words in Settings still need explaining: the names in Text Reader, 'I Use the Program Magpie' (on by default, although nobody said so), 'Special Cases' and 'Lookup'. Text Size is greyed out without a visible reason. Evidence: settings-light-100.png.
9. At 16 pixels, the size in the taskbar corner, the icon's character runs into its lower brackets. Evidence: fourth/icon.png.
<!-- end of the scorecard -->

## How to measure

In a normal PowerShell window, from this folder:

```powershell
venv\Scripts\python -m tests.goals
```

It takes about 8 minutes. A test window opens on the second screen. Nothing may cover it, and nothing else heavy should run (no game, no video editing). It never uses the mouse, the keyboard or the real settings. `--memory` adds the memory run of 10 minutes, `--hour` one of an hour. `--help` shows the rest.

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

- Reading (5): the text was read exactly right. Spaces and punctuation don't count.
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
- Translating without a break (2): 10 minutes, the user's choice of 25 December 2026 (an hour before that). After 5 minutes of warm-up, neither Moji nor the translator grows by more than 30 MB, and it is still translating at the end. The result must come from the code that is reviewed.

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
