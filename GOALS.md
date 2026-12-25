# Goals

**One app that translates anything on screen (games, visual novels, manga, shows, apps) from Japanese, Chinese and Korean. It feels instant, never flickers, blends in, and is easy for someone who has never used a tool like this.**

Work goes on until the separate reviewer gives **90 of 100 points**. The graph with every step is `dist/results.html`.

## Scorecard

<!-- scorecard: written by python -m tests.goals -->
**The reviewer's grade (this is the one that counts): 85.8 of 100**, 2026-12-25, commit `9a5da31`

**Measured last: 95.5 of 100**, 2026-12-25, commit `9a5da31`

| Goal | Points | Measured | Reviewer | Evidence |
|---|---|---|---|---|
| **Speed** | **25** | **23.8** | **21.5** |  |
| New subtitles and dialogue in a region in under 0.4 s | 7 | 6.3 | 6.1 | 19 of 21 in time, median 0.27 s, longest 0.58 s. Reviewer: Fixed run: 19 of 21 in time, median 0.27 s. My own texts: 18 of 21, median 0.24 s, longest 0.55 s. The late ones are always the countdown and a finished Korean or Chinese caption (0.44 to 0.58 s). |
| New subtitles and dialogue in Full Screen in under 0.6 s | 6 | 5.4 | 5.4 | 28 of 31 in time, median 0.38 s, longest 0.88 s |
| Under heavy graphics load: a menu's first translation in 1 s | 4 | 4.0 | 2.0 | 4 of 4 in time, median 0.82 s, longest 0.84 s. The pretend game ran at 60 pictures per second. Reviewer: Fixed run: 4 of 4 in time (longest 0.84 s). My own menus: only 2 of 4. The second page had its first label after 1.34 s and 1.04 s at 60 pictures per second (third/mine/menu-under-load.json). Scored by my menus, as last time. |
| Under heavy graphics load: the whole menu in 2 s | 4 | 4.0 | 4.0 | 72 of 72 in time, median 1.01 s, longest 1.43 s. The pretend game ran at 60 pictures per second |
| Under heavy graphics load: a menu seen before in 0.3 s | 4 | 4.0 | 4.0 | 72 of 72 in time, median 0.11 s, longest 0.15 s. The pretend game ran at 60 pictures per second |
| **Steadiness** | **20** | **20** | **17.1** |  |
| Animated menu with 36 labels: nothing flickers, disappears or stays behind | 4 | 4.0 | 3.8 | no problem, 108 texts. Reviewer: No problem in the fixed run and in a run with my own 36 + 36 labels (108 texts each). A page seen before is now back in 0.16 to 0.17 s, once with a few labels only after 0.97 s. The 2 'changed' in my first run come from my own two similar labels, not from Moji. Small deduction: after a change to a new page the old labels stand on the wrong items for 1.7 to 2.0 s. |
| Video and subtitles: the same | 4 | 4.0 | 4.0 | no problem, 24 texts |
| Scrolling: the same | 4 | 4.0 | 4.0 | no problem, 20 texts |
| A window that is moved: the same | 4 | 4.0 | 1.8 | no problem, 18 texts. Reviewer: The fixed run is clean, but all 3 of my varied runs failed in the same way: when the window rests with its title bar just touching the lowest pixels of a line, the translation stays for 2.8 s, drawn over that window with a black smear across its title bar (third/z_mv.png). After that the line stays Japanese for about 0.5 s. White boxes also show in the window's shadow (third/z_mv2.png). My run gives 1.8 by the official rule. |
| A window on top, and other tabs: the same | 4 | 4.0 | 3.5 | no problem, 50 texts. Reviewer: No problem in the fixed run, 50 texts. The 4 'missing' in my varied run come from the test scene, which moves its own text a little when the window closes; translations were visible there. A light box in the window's shadow stays behind 'Train fares will increase', also for a moment after the window is gone (third/z_mv.png, last row). |
| **Accuracy** | **15** | **14.7** | **13.9** |  |
| Text is read exactly right (137 fixed lines) | 5 | 4.9 | 4.8 | 134 of 137 lines read exactly right. Reviewer: 134 of 137 fixed lines and 37 of 37 of my own read exactly right. The Chinese letter forms on glowing labels are gone. Still misread: 걔 as 개, and the edge of two manga lines (一緒に帰ろう without 一, 他已经不在这里了 without 了). |
| Translations say the right thing (the same lines) | 10 | 9.8 | 9.1 | 134 of 137 lines translated right. Reviewer: Fixed: 134 of 137. My own: 37 of 37 (the one 'wrong' was my pattern, 'avoiding eye contact' is right). Reading all of them, more are off: 'I'll wait until morning' for 朝まで待ちな (an order to the other person), the storm is lost in こんな嵐の夜に and it starts with 'Guest,', はずす 'Miss', 商品已下架 'out of stock', 걔 'Dogs', 'Are what you said yesterday still valid?', 'Due to heavy snow causing numerous domestic flight cancellations', headlines as orders ('Host a lecture by a famous author'). |
| **Ease of use** | **15** | **14.2** | **13.4** |  |
| A new user starts translating in two clicks | 5 | 5.0 | 4.6 | 2 of 2 tests pass. Reviewer: 2 of 2 tests pass, for a region and for Full Screen, with a new user's settings. But the test leaves out the guide that opens on the first start: through it, it takes three clicks (Next, Next, Start). |
| A newcomer understands every label | 3 |  | 2.2 | Mostly plain, and nearly every odd setting has an (i). A newcomer still wouldn't understand: Text Reader with Chrome Screen AI, Meiki OCR, Mida + VOCR6 and OWOCR (WebSocket); Works With Magpie; Send Smaller Pictures; Popup Content and Popup Appearance (which popup?); Colors of Moji next to Color Theme; Lookup; Special Cases; Graphics memory; DeepL and Google Cloud API Key. Read in settings-light-100.png and in settings_dialog.py. Nothing changed since the last review. |
| A short first-time guide | 3 | 3.0 | 2.8 | 9 of 9 tests pass. Reviewer: 9 of 9 tests pass and show all that GOALS.md asks for. Three short, clean steps (guide-light-100.png). The last step is still hard to follow: 'Hold Shift: The same while Moji doesn't translate.' |
| Presets for Game, Subtitles, Manga and Reading | 4 | 4.0 | 3.8 | 5 of 5 tests pass. Reviewer: 5 of 5 tests pass: one click, own changes are only replaced after a question, the chosen one is marked. After the guide they are only in Settings, not on the bar, and the tests check settings, not the effect on the screen. |
| **Look** | **10** | **7.9** | **7.6** |  |
| Translations match the screen around them | 4 |  | 2.4 | Plain pages, panels, subtitles and dialogue boxes are nearly perfect (fixed/screen-1.png, game-1.png, movie-1.png). But in the live chat one line is about one and a half times as large as all others, and the stream's title and the smaller line below it became one text in one size and the wrong order (third/b/custom-1.png). On my choice buttons 'Cross the river together' is far right of the middle while the other two are centered (third/custom-1.png). Glowing labels have blurry boxes in old background colors behind them (third/z_many.png). |
| Translations are always readable | 3 | 3.0 | 2.7 | 190 translations: 0 with weak contrast, 0 too small, 0 on top of another one. Reviewer: 190 fixed translations and all of mine: none with weak contrast (lowest 5.3), too small or on top of another one. But 'The new library will open next month.' has a black smear through its lower half for 2.8 s when a window touches it (third/z_mv.png), which the check doesn't count. |
| Settings and bar are clean and modern in every theme at 100%, 125% and 150% | 3 |  | 2.5 | Looked at all six themes across 100%, 125% and 150%: tidy, modern, nothing cut off, no weak contrast in look.json. Small faults: long pages of similar switches, greyed-out settings without a visible reason (Send Smaller Pictures, Text Size), and very pale languages on the bar in Lookup (bar-150.png). The middle of the Translate page isn't in any picture. |
| **Features** | **10** | **10** | **9.2** |  |
| The bar can be dragged anywhere and remembers its place | 2 | 2.0 | 2.0 | 10 of 10 tests pass |
| Bar opacity from 10% to 100% | 1 | 1.0 | 0.9 | 4 of 4 tests pass. Reviewer: 4 of 4 tests pass: 10% to 100%, live preview, full brightness under the mouse. The real mouse over the real bar isn't shown. |
| Follow one window | 2.5 | 2.5 | 2.3 | 15 of 15 tests pass. Reviewer: 15 of 15 tests pass: choosing, moving, resizing, minimized, covered and closed, and a real window of another program. Translating a followed window with the real text reader and translator isn't shown anywhere. |
| Hold a key to see the original and look up Japanese words | 2.5 | 2.5 | 2.4 | 7 of 7 tests pass. Reviewer: 7 of 7 tests pass: the original while the key is held, the same picture back in under 0.1 s, and a meaning for a Japanese word meanwhile. The key, the mouse and the text reader are pretended. |
| New icon: 文 in four corner brackets, clear at 16 pixels | 2 | 2.0 | 1.6 | 11 of 11 tests pass. Reviewer: 11 of 11 tests pass, and it is good from 32 pixels up. At 16 pixels the legs of 文 melt into the lower brackets, so it looks like a small figure, and the pause badge hides one bracket (third/icon.png). |
| **Reliability** | **5** | **5** | **3** |  |
| All tests pass | 2 | 2.0 | 2.0 | 374 tests, all pass |
| Moji starts, and nothing crashes or logs an error | 1 | 1.0 | 1.0 | Moji starts and logs no error |
| Memory stays steady for an hour | 2 | 2.0 | 0.0 | 60 minutes, 1479 translations: Moji +26 MB, translator +26 MB. From older code: run it again before a review. Reviewer: The scorecard says that the one-hour result is from older code (a54a8fb1db86). The code has changed since, so by the rules there are no points. That older run passed closely: Moji +26 MB, translator +26 MB, limit 30. |

**The biggest problems that the reviewer found**

1. There is no memory result for the code as it is now. The only one-hour run is from before the last changes to worker.py and watch.py, so 2 points are gone until it is measured again. Evidence: the scorecard, 'From older code'. A run shorter than 60 minutes gets 0 from score.py too.
2. When a window is left with its title bar just touching a translated line, the translation is drawn over that window with a black smear across its title bar, for as long as the window stands there (2.8 s in the test). Then the line stays Japanese for half a second. It happened in 3 of 3 runs with other sizes and places, never in the fixed one. Evidence: third/z_mv.png, z_mv2.png, a/r3_a.json, b/r3_b.json.
3. Next to a demanding game, the first translation of a new menu is only sometimes there within 1 s. With my own menus the second page needed 1.04 and 1.34 s. Evidence: third/mine/menu-under-load.json.
4. Text sizes and lines are sometimes wrong in lists: one chat message is about one and a half times as large as the others, and a title and the smaller line under it are merged into one text, in one size and the wrong order. Evidence: third/b/custom-1.png.
5. Some translations are wrong or odd: 朝まで待ちな (wait until morning) became 'I'll wait until morning', はずす (unequip) is 'Miss', 商品已下架 (no longer sold) is 'out of stock', 걔 (he or she) becomes 'Dogs', and headlines sound like orders ('Host a lecture by a famous author').
6. A big animated menu shows the old page's labels on the new items for 1.7 to 2.0 s when the page is new. Pages seen before are fine now (0.16 s). Evidence: many_labels in third/fixed/scenes.json and a/r3_a.json.
7. Over a moving picture, blurry boxes in old background colors show behind glowing labels, so one sees that something was put on top. Evidence: third/z_many.png.
8. A translation on a centered button can sit far off the middle, while its neighbors are centered ('Cross the river together'). Evidence: third/custom-1.png.
9. Some words in Settings still need explaining: Text Reader with Chrome Screen AI, Mida + VOCR6 and OWOCR (WebSocket), Works With Magpie, and Colors of Moji next to Color Theme. At 16 pixels the icon's 文 runs into its lower brackets.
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
