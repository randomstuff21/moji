# CLAUDE.md

Moji is a PyQt6 tray app that reads text on screen with OCR. It has two separate modes: **lookup** (a Japanese dictionary popup under the mouse) and **translate** (Japanese, Chinese and Korean into the user's language, drawn over the screen).

It is a fork of [meikipop](https://github.com/rtr46/meikipop) by rtr46 (GPL v3, `upstream` remote). Keep the license and the credit.

## How to work

- I'm new to coding. Explain what you changed and why in plain English.
- Finish the whole goal, including related bugs you find on the way. Ask before adding new features or changing a product decision.
- Commit and push finished work to the working branch without asking. Only ask before merging into main, publishing, or changing an existing test, limit or target.
- Test what you changed. Check more thoroughly for risky changes and bugs that are hard to reproduce.
- Run all tests and the release check before you say you're done. If you have a question about a test, ask it as soon as you know, not at the end.
- Delete a round's recording (`dist/real`) as soon as it passes, and keep at most 5 GB of recordings.
- Never change a test, a limit or a target in `GOALS.md` without showing me the change and getting my yes first. Adding a new, stricter test is fine. If you think a test is wrong, leave it alone and ask me right away.
- After any change to translate mode or the overlay, run the verify skill before saying it's done.
- Never move or click my real mouse, and never use my real Moji settings, when testing. This also counts for one-off scripts:
  - Every test file starts with `import tests`, which sets a temporary settings folder (`MOJI_DATA_DIR`) and makes code that moves the mouse fail. Click with `QTest` on the widget or with `button.click()`.
  - Start the app or an exe only with `venv/Scripts/python tests/start_safely.py [path to Moji.exe]`. It uses a temporary folder, checks that it was really used, closes that Moji again and deletes the folder. Changing `LOCALAPPDATA` does not work.
- Before a release, run all unit tests together in one go, the way GitHub does, not split into parts: one test file can break another. `venv/Scripts/python -m tests.release_check` does that, the Windows build and the check for personal data. It must pass before a version tag is pushed.
- The tests barely cover the UI. After a visual change, tell me exactly what to open and what I should see.
- Moji only supports Windows for now. Build and test for Windows. Don't remove or knowingly break Mac and Linux code.
- Never commit API keys. Users' keys belong only in their own `config.ini`, which is outside the repo.
- After finishing a task, update PROGRESS.md and remove old entries.

## Product decisions

- Goal: lookup and translate both work on anything on screen, including games, shows, manga and web pages.
- Everything must work on first launch with no API key and no technical setup. Options that need a key or a local AI are extras.
- The UI should look clean and modern, and a newcomer should understand every label.
- The lookup popup is Yomitan-style: large word with furigana, part-of-speech tags, then definitions. No "forms" section, and frequency stays an optional setting that is off by default.
- Chrome Screen AI is the default OCR. If it can't load, Meiki OCR fills in for that session. Google Lens is never picked automatically, because it sends screenshots online.
- Free Google is never used for whole-screen translation, because it gets rate-limited.
- A translation never flickers. While the same text is on screen, its translation doesn't blink, move, resize or change its wording, font or color. When one text changes, the old translation stays until the new one is ready, but never longer than its original is on the screen. When a whole page changes, the old translations go at once and the new ones come up together. Text that is really gone, covered or moved loses its translation at once.
- Translations belong to the window that their text is in. They never lie on another window.

Decided but not built yet (update this list when one is finished):

- An optional Jiten on/off toggle that colors words by how well the user knows them. The app must work fully without it.

## Commands

Run from the repo root. The virtualenv is `venv/` (Python 3.12, editable install).

```bash
venv/Scripts/python -m pip install -e .               # install or refresh dependencies
venv/Scripts/moji                                     # run the app

venv/Scripts/python -m unittest discover -s tests     # all tests
venv/Scripts/python -m unittest tests.test_translate  # one file
venv/Scripts/python -m tests.release_check            # everything a release needs, 2 minutes
venv/Scripts/python -m tests.goals                    # measures everything and prints the scorecard, 8 minutes
```

- Tests use plain `unittest`. There is no pytest or linter.
- `TestOffline` is skipped on Windows, so a local run does not test `translate/offline.py`. Say so when you change that file. GitHub runs all tests on Windows, and only the offline translator tests on Linux.

These **overwrite the user's `dictionary.pkl`**, so ask before running them:

```bash
venv/Scripts/meikipop build-dict
venv/Scripts/meikipop import-yomitan-dict-html dict.zip     # keeps formatting
venv/Scripts/meikipop import-yomitan-dict-text a.zip b.zip  # text only
```

Pushing a `v*` tag publishes a release. Don't do that unless I ask.

## Names

Users see "Moji" (`APP_NAME` and `APP_VERSION` in `config/config.py`). The Python package, data folders, build specs and the `pyproject.toml` version still say `meikipop`. Don't rename them as a side effect of other work: the data folder holds users' settings and dictionary.

## Read this first when you work on

| Subject | File |
|---|---|
| Translate mode, the overlays, the control bar, subtitles, translation engines, the offline translator | `docs/TRANSLATE_MODE.md` |
| Lookup, the popup, OCR engines, the dictionary code, settings, screen coordinates | `docs/ARCHITECTURE.md` |
| Adding an OCR engine | also `docs/CUSTOM_OCR_PROVIDER.md` |
| Building the exe, GitHub's automatic tests, `translate/offline.py`, a release | `docs/BUILD_AND_RELEASE.md` |
| The monthly dictionary update (the JMdict licence requires it) | the `update-dictionary` skill |
| Checking translations on the screen | the `verify` skill |
| The goals, the score and how it is measured | `GOALS.md` |
| Working toward 9 out of 10 without the user | the `improve` skill |

When you change how something works, update its file.

## Mistakes to avoid

Code paths are relative to `src/meikipop/`.

- Never touch widgets from a worker thread. Send a Qt signal instead, or let the popup poll.
- Every OCR `scan()` call must hold `ocr_processor.ocr_lock`.
- Nothing slow may run in the translate mode's watching thread. One missed or misread scan must never remove or change a translation.
- Online services never get more than they need: no extra screenshots for online OCR, and no context lines for online translators.
- A new thread that blocks needs a wake-up in `run_gui`'s shutdown.
- Tests that change `config` must restore the values and must never call `config.save()`.
- OCR and engine `NAME` strings are saved in users' configs, so never rename them. Change `DISPLAY_NAMES` in `gui/ui_theme.py` instead.
- Downloads are pinned: update the URL or version, SHA-256 and size together. **Never replace or delete a published dictionary**, because released versions of Moji depend on it.
- Screenshots use physical pixels and Qt uses logical ones. Convert with `physical_to_logical`.
- A new OCR provider must be added to every PyInstaller spec, or it will be missing from the exe.

## Handoff file

`Documents\Handoff\MOJI.md` tells another AI how to take over this project. Only update it when I ask, never automatically. When you do, replace old lines instead of adding to them, keep it under two pages, and leave out bugs, daily progress, keys and passwords.

## Reports for the chat Claude

I plan this project in a separate Claude chat that can read this folder but can't see Claude Code sessions. So that I never have to paste or screenshot results:

- At the end of every task that changed something, tested something or answered a question about how Moji works, save your final report as a new file in `claude-reports/`, before you send it. Name it `YYYY-MM-DD-HHMM-short-title.md`, in Eastern time.
- Save the full text of the report, not a shorter version. Start it with the task in one line and its status: done, partly done, or blocked.
- Always include what changed, test results, any test, limit or target you edited and why, what I should open and look at, anything that didn't match what you were told, and questions for me.
- If you stop early or get blocked, save a report anyway. In a long loop, save one at the end of each round.
- Never edit or delete an older report. Never put API keys or passwords in one.
- This repo is public. `claude-reports/` is in `.gitignore`: never commit, force-add or push it.
