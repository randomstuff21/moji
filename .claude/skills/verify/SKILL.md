---
name: verify
description: Check on the real screen that Moji's translations don't flicker, move, change or stay behind, and how fast they appear and disappear. Use after any change to translate mode or the overlay (translate/, gui/translate_overlay.py, gui/blend.py, or the OCR they use), and when the user reports flicker, leftover translations or slow subtitles.
---

# Verify translations on screen

Shows changing Japanese text in a test window, runs Moji's real screenshots, OCR, translate worker and overlay on it, records every picture the overlay paints, and compares that with what could really be read at that moment.

## Before you run it

- Tell the user first: a test window opens on their second screen (or the only one) for about 6 minutes, and fills that screen in some scenes. It stays on top but takes no focus. They can keep working on another screen, as long as nothing covers it, not even a taskbar preview.
- It never uses the real mouse, the keyboard or the real settings. It is Windows only and needs Chrome Screen AI in `~/.config/screen_ai`.
- Run only one at a time: two would cover each other. Other heavy work at the same time makes the delays wrong.

## Run it

From the repo root:

```bash
venv/Scripts/python -W ignore -X utf8 -m tests.on_screen.check                      # all scenes, about 6 minutes
venv/Scripts/python -W ignore -X utf8 -m tests.on_screen.check captions still       # only these, 10 to 40 s each
venv/Scripts/python -W ignore -X utf8 -m tests.on_screen.check game --runs 5        # for something that happens only sometimes
venv/Scripts/python -W ignore -X utf8 -m tests.on_screen.check --translator balanced  # the real offline translator
venv/Scripts/python -W ignore -X utf8 -m tests.on_screen.check --style solid        # the Solid Box style
venv/Scripts/python -W ignore -X utf8 -m tests.on_screen.check subtitles --vary 5  # other fonts, sizes and places. Any number
```

- After changing how text is read, grouped, sized or placed, also run the two game menus. They show nothing on the screen, take 20 s each and must have 0 for everything but `labels`, `translated`, `right_at_the_end` and `appears`: `-m tests.on_screen.game_menu game_menu` and `korean_game_menu`, each also with `--misreads 0.3`. Then the same with `-m tests.on_screen.art_menu art_menu` and `korean_art_menu`: slanted, outlined, glowing and brush letters beside icons over moving pictures.
- While fixing something, run only the scene that shows it. Before saying it is done, run all scenes once.
- The final run must be in a real PowerShell window (the Terminal panel, or ask the user), because a real console behaves differently from a tool that only collects the output.
- The pretend translator is the default, so results can be repeated. Use the real one after changing `translate/offline.py`, prompts or timing. It only reads the user's downloaded model and never downloads one.

| Scene | What it shows |
|---|---|
| `subtitles` | lines that follow each other over a moving film |
| `captions` | a caption that grows word by word |
| `still` | the same text for 14 s, next to a video and a blinking cursor. Also checks that the recording is what the screen really shows |
| `disappearing` | texts that go away one by one and all at once |
| `covered` | a window over the text, another tab, and scrolling |
| `game` | a menu, a countdown and dialogue typed letter by letter |
| `korean`, `chinese` | a page, subtitles over a video, and a window on top |
| `korean_captions`, `chinese_captions` | subtitles over a film, then a caption that grows word by word |
| `screen` | whole-screen translation: a page with a video, another window that cuts through a line, a new page |
| `menu` | whole screen: a game menu with 18 labels over moving pictures, another page, and both again |
| `movie` | whole screen: subtitles in three languages over a film, then a dialogue box |
| `many_labels` | whole screen: 36 labels that glow and sway, with sparks and a moving highlight |
| `scrolling` | a page that is scrolled smoothly |
| `moving_window` | a window with text that is dragged over a page |

Add `--steps` to see how long each step takes, from waiting for a reading to drawing. Texts whose translation is already known skip some steps, so measure `menu` with one run at a time.

## Read the results

| Column | Meaning | Allowed |
|---|---|---|
| flickers | the translation was gone while its text was still there | 0 |
| changed | wording, size, color, place or pixels changed although the text didn't | 0 |
| leftover | a translation was drawn where its text wasn't, or stayed too long | 0 |
| missing | text that was there for over 1 s never got its translation, or a number wasn't updated | 0 |
| late | took longer to appear than the scene's limit in `SCENES` | 0 |
| appears / goes away | delay in seconds: median/longest | see `SCENES` |

- **PASS** (exit code 0): everything is within the limits. If a line is missing from the printout, look in `dist/verify/results.json`.
- **FAIL**: each problem is listed with its time, length and text. `dist/verify/` has pictures from just before and during the first six problems of each scene, and `results.json`. Look at the pictures before deciding what is wrong. If you think the test is wrong rather than Moji, leave it alone and tell the user at the end: tests and limits only change after their yes.
- **UNSURE**: not a fair test. Even after three tries, another window or a taskbar preview was on top, the PC was too busy, or the recording didn't match the screen. Run it again. It is never a pass.
- Usual numbers with the pretend translator (RTX 4070 SUPER PC): appears 0.1 to 0.6 s, longest about 1.7 s in the first full-size scenes while the OCR warms up. `menu` with Balanced: 1.2 s, longest about 2 s. Goes away in 0.02 to 0.08 s.
- Never raise a limit or remove a scene to make it pass. Tell the user what fails.

## What it can't tell

- It records what Moji draws, not the light from the monitor. A flash that comes from Windows or the graphics driver can only be judged by eye.
- Real games in exclusive fullscreen, vertical text, online translators, and the separate text box below a region are not covered. Say so if the change is about one of those.
- The pretend translator says nothing about the quality of translations.

## Other texts and scenes

`--texts my.json` replaces lists of texts in `stage.py`, for example `{"SUBTITLES": ["..."]}`. `--scene-file my.py custom` plays a scene of your own: a function `scene(stage)` like the methods in `stage.py`, plus `FULL_SCREEN = True` or `False` and `LANGUAGE = "ja"`. `--save name.json` keeps the results under another name.

## Changing it

The scenes are in `tests/on_screen/stage.py`, the limits and the recorder in `check.py`, and the comparison in `measure.py` (unit tests: `tests/test_on_screen_measure.py`). After changing one of them, prove that it still catches a problem: make Moji hide its overlay for 40 ms every few seconds, see it fail, and undo that.
