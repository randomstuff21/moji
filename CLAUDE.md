# CLAUDE.md

Moji is a PyQt6 tray app that reads text on screen with OCR. It has two separate modes: **lookup** (a Japanese dictionary popup under the mouse) and **translate** (Japanese, Chinese and Korean into the user's language, drawn over the screen).

It is a fork of [meikipop](https://github.com/rtr46/meikipop) by rtr46 (GPL v3, `upstream` remote). Keep the license and the credit.

## How to work

- I'm new to coding. Explain what you changed and why in plain English.
- Finish the whole goal, including related bugs you find on the way. Ask before adding new features or changing a product decision.
- Test what you changed, then run the full test suite once at the end. Check more thoroughly for risky changes and bugs that are hard to reproduce.
- After any change to translate mode or the overlay, run the verify skill before saying it's done.
- Never move or click my real mouse, and never use my real Moji settings, when testing. This also counts for one-off scripts:
  - Every test file starts with `import tests`, which sets a temporary settings folder (`MOJI_DATA_DIR`) and makes code that moves the mouse fail. Click with `QTest` on the widget or with `button.click()`.
  - Start the app or an exe only with `venv/Scripts/python tests/start_safely.py [path to Moji.exe]`. It uses a temporary folder, checks that it was really used, and closes that Moji again. Changing `LOCALAPPDATA` does not work.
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
- A translation never flickers. While the same text is on screen, its translation doesn't blink, move, resize or change its wording, font or color. When the text changes, the old translation stays until the new one is ready. Text that is really gone, covered or moved loses its translation at once.

Decided but not built yet (update this list when one is finished):

- An optional Jiten on/off toggle that colors words by how well the user knows them. The app must work fully without it.

## Commands

Run from the repo root. The virtualenv is `venv/` (Python 3.12, editable install).

```bash
venv/Scripts/python -m pip install -e .               # install or refresh dependencies
venv/Scripts/moji                                     # run the app

venv/Scripts/python -m unittest discover -s tests     # all tests
venv/Scripts/python -m unittest tests.test_translate  # one file
```

- Tests use plain `unittest`. There is no pytest or linter. Every push to `main` runs them on Windows and Linux and builds the Windows app (`.github/workflows/main.yml`). It never publishes a release.
- `TestOffline` is skipped on Windows, so a local run does not test `translate/offline.py`. The Linux job runs it and fails if any of it is skipped. Say so when you change that file. `tests/test_offline_windows.py` covers unpacking, starting and stopping on Windows with a pretend translator.
- After changing the offline translator, its engine or its model, start the `offline translator check` job by hand (Actions tab). It runs the real one through the built `Moji.exe` on a PC without a graphics card and reports the translations and times.
- Pull requests and releases are Windows only. The Linux and macOS build files are kept but unused.

These **overwrite the user's `dictionary.pkl`**, so ask before running them:

```bash
venv/Scripts/meikipop build-dict
venv/Scripts/meikipop import-yomitan-dict-html dict.zip     # keeps formatting
venv/Scripts/meikipop import-yomitan-dict-text a.zip b.zip  # text only
```

To build the Windows exe, install PyInstaller first because it isn't in the venv by default:

```bash
venv/Scripts/python -m pip install pyinstaller
venv/Scripts/python -m PyInstaller meikipop.win.x64.spec
```

Pushing a `v*` tag publishes a release. Don't do that unless I ask. It needs a matching `APP_VERSION`, notes in `docs/release-notes/<tag>.md`, and a passed `main` run for that commit. `release.yml` then checks that run's zip for personal data and publishes that same zip. A `-` in the version makes it a pre-release. Push only that one tag: the local repo also has upstream's tags.

## Names

Users see "Moji" (`APP_NAME` and `APP_VERSION` in `config/config.py`). The Python package, data folders, build specs and the `pyproject.toml` version still say `meikipop`. Don't rename them as a side effect of other work: the data folder holds users' settings and dictionary.

## Architecture

Paths below are relative to `src/meikipop/`.

### Lookup pipeline

`main.py:run_gui` builds every component around one `SharedState`. Each stage is a daemon thread, connected by `LatestValueQueue` (`utils/lastest_queue.py`, sic). It holds one value: new items replace unprocessed ones, and `trigger()` re-delivers the last one.

```
ScreenManager -> ocr_queue -> OcrProcessor -> hit_scan_queue -> HitScanner -> lookup_queue -> Lookup -> Popup
```

- Moving the mouse re-runs only the hit scan on the last OCR result, not OCR. One exception: if the hotkey is down and nothing is under the resting mouse, `HitScanner` OCRs a small area around it once (`ocr/nearby.py`). This is only for providers with `runs_locally = True`, so online engines never get extra screenshots.
- In auto-scan mode, `OcrProcessor` sets `screenshot_trigger_event` after each scan to keep the loop going.
- Never touch widgets from a worker thread. Workers call `Popup.set_latest_data`, and the popup polls it on the Qt main thread.
- The popup holds `shared_state.screen_lock` while visible, so Moji can't screenshot its own popup.
- On shutdown, `run_gui` sets `running = False` and wakes every queue. A new thread that blocks needs a wake-up there too.

### Translate mode

While `config.translate_enabled` is on, `ScreenManager`, `Lookup` and `Popup` skip their work. Turning it off must set `screenshot_trigger_event` to restart lookups (see `TranslateController._after_change`).

- `translate/worker.py` runs its own screenshot, OCR and translate loop. It shares the OCR backend with lookup, so every `scan()` call must hold `ocr_processor.ocr_lock`.
- Three things run side by side. **Watching** (about 20 looks a second) compares the pixels behind each translation (`translate/watch.py`), and is the only thread that changes `blocks` and `hidden`. **Reading** is the OCR. **Translating** gets only new, settled text.
- The pixels decide first (`TranslateWorker._follow`). Letters that are gone, covered or moved hide the translation at the next look. If other text seems to be there now, the block is only in doubt (`doubt_since`): it stays, and the OCR reads again at once. Other text makes it `outgoing`, so it stays until the new translation replaces it in one step (`replaces`, `_swap_in`). Finding no text two times in a row (three if the pixels still look like text, or over a video) hides it.
- Pixels can't tell a new subtitle from other text in a window or tab that came up on top. Windows can: each block remembers the windows over it and the title of its own (`on_top`, `utils/open_windows.py`). If one of those changed at about the same time as the letters, the text is covered and is hidden at once. Scrolling (`Watched.scrolled`) and a whole new page (`_is_new_page`) count the same. Titles that keep changing are ignored.
- One missed or misread scan must never remove or change a translation. Text that moved or comes back gets its translation again without OCR or translation.
- A block's `spot` is where its translation is drawn. It is set once and shared by copies of the block, so nothing moves while the text stays. A window over the space next to the text cuts the translation off there (`clip`) instead of resizing it.
- **Subtitles** (`TranslateWorker.subtitles`): a custom region of up to a third of the screen's height, with a local OCR engine, has its own quick path. It is read as soon as the letters change and about 8 times a second over a video. A line is translated after one reading (`_is_line_ready`) and corrected only if two later readings agree with each other and not with it (`_was_misread`). A caption that grows word by word is translated in steps (`PARTS_EVERY`), and the shorter text stays until the longer one is ready. Up to three translations run at once offline, so a new line never waits. Online translators only get complete lines.
- Tried for subtitles and left out, because one line only takes 60 to 110 ms to translate: showing the translation while it is written (saves about 60 ms, but the text would move) and fewer earlier lines as context (saves about 1 ms, and none at all made translations wrong).
- Nothing slow may run in the watching thread, or old translations stay visible longer. Unit tests without threads call `_tick`, which then does everything itself.
- Numbers that change (a countdown) are swapped into the existing translation.
- `TranslateWorker.effective_engine()` can override the user's chosen engine.
- Results reach the GUI through Qt signals to `TranslateController` (`gui/translate_overlay.py`), which owns the overlays, mode switching and global hotkeys (Windows only).
- The control bar (`gui/control_bar.py`) only changes settings through `TranslateController`, `ScreenManager.choose_area` and the tray, then redraws itself in `refresh()`. It follows changes made elsewhere through `TranslateController.state_changed`. It never takes the keyboard focus. It is left out of screenshots, so its window must be in `open_windows.see_through`, or the text behind it counts as covered. It hides while a box is drawn (`hideWhileDrawing`). `config.control_bar_enabled` turns off the bar and its tab, so everything on it must also be possible from the tray or Settings. Pausing (`config.is_enabled`, never saved) goes through `TrayIcon.toggle_enabled_state`.
- `config.translate_style` is `blend` (default) or `solid`. For `blend`, the worker finds each text's colors, size, alignment and free space in the screenshot (`translate/look.py`, screenshot pixels), and `gui/blend.py` places and draws the translation. Similar texts get one size and color (`look.match_styles`) and one font size per menu (`blend.arrange`). Once shown, a style stays: only the cover follows the background (`look.with_background`). Blocks and looks are replaced, not changed.
- The offline translator also gets the last few lines and nearby text as context (`describe_context` in `translate/offline.py`). Online engines must never receive it.
- Engines live in `translate/engines.py` and are registered in `ENGINES`. The exception type sets the retry: `RateLimited` backs off for longer each time, `ModelNotReady` retries in 2 s, any other `TranslationError` pauses 10 s.
- Error blocks start with `⚠`. The worker and overlay rely on that prefix to recognize errors.
- `translate/offline.py` downloads a pinned llama.cpp build and model after the user agrees, then runs it as a local process that closes when idle. When changing either one, update its URL, SHA-256 and size together.
- The models are the levels in `MODELS`, best first: `best`, `balanced` and `lightweight`, plus `original` only for people who already have it. `best` is never recommended automatically, because it slowed a game down in our test. `config.offline_quality` is empty until the user chooses. A yes to one level never downloads another. Each level has its own entry in `utils/downloads.py` and its texts in `gui/quality_picker.py`.

### OCR providers

`OcrProcessor` finds any package in `ocr/providers/` whose `__init__.py` exports an `OcrProvider` subclass. `ocr/providers/dummy/` is the template and `docs/CUSTOM_OCR_PROVIDER.md` (in the repo root, not `src/meikipop/`) is the guide.

- The saved engine loads on a background thread (`OcrProcessor._load`), so `ocr_backend` is `None` until it is ready. A fallback is never written to `config.ocr_provider`.
- A provider that needs files downloads them in `prepare()`. Screen AI is pinned: update its version, package ids and SHA-256s together. A copy in `~/.config/screen_ai` wins over the downloaded one.
- Boxes are 0 to 1 with **center** coordinates.
- Providers that return lines should use `group_lines_into_paragraphs` from `ocr/providers/postprocessing.py`. Keep only lines that pass its `is_wanted`, and keep the spaces between words when `is_korean`. Both count Korean only in translate mode: lookup is Japanese only.
- `reads_korean = False` (Meiki, Mida) makes translate mode say so. Those engines turn Korean into nonsense Japanese.
- Add a new provider to `datas` and `hiddenimports` in every PyInstaller spec, or it will be missing from the exe.

### Dictionary

- `dictionary/customdict.py` reads `dictionary.pkl`. `scripts/build_dictionary.py` and both Yomitan importers write it. A format change must be made in all four.
- If the file is missing, `gui/dictionary_setup.py` downloads the pinned copy from this fork's `dictionary-YYYY-MM-DD` release and checks its SHA-256 before opening it. A `dictionary.pkl` the user built or imported is never checked or replaced.
- `normalize_long_vowels` in `dictionary/lookup.py` fixes OCR misreading ー. Translate mode uses it too.
- `config.popup_layout` picks the popup renderer: `yomitan` (default, `gui/entry_render.py`) or `classic` (in `gui/popup.py`). Only `classic` shows formatting from `import-yomitan-dict-html`, because `yomitan` escapes HTML.

#### Updating the dictionary

Do this about once a month: the JMdict licence requires regular updates. Publishing needs my OK each time. **Never replace or delete a published dictionary**, because released versions of Moji depend on it.

1. Download a fresh `dictionary.zip` from upstream's [`dictionary-latest`](https://github.com/rtr46/meikipop/releases/tag/dictionary-latest) release. Never use the `dictionary.pkl` on my PC. It may contain dictionaries I imported.
2. Inspect it without unpickling. The zip must hold only `dictionary.pkl`, and this must print nothing (Git Bash). If anything looks odd, stop and tell me.
   `venv/Scripts/python -I -X utf8 -m pickletools dictionary.pkl | grep -E '^ *[0-9]+: .{1,6} +(GLOBAL|STACK_GLOBAL|INST|OBJ|NEWOBJ|NEWOBJ_EX|REDUCE|BUILD|EXT[124]|PERSID|BINPERSID)'`
3. Check that the data sources and licenses in `scripts/build_dictionary.py` and the last release's notes haven't changed.
4. Publish the zip unchanged as a new release `dictionary-YYYY-MM-DD` on `randomstuff21/moji`, marked as a pre-release so it never becomes "Latest". Copy the credits from the last one.
5. Download it back without being signed in and compare the SHA-256.
6. Update `DICTIONARY_RELEASE` and `DICTIONARY_SHA256` in `dictionary/customdict.py` together, then run `tests.test_dictionary_download`.

### Settings

`config` is a singleton that loads `config.ini` on import, from `%LOCALAPPDATA%\meikipop\` on Windows or from the folder in `MOJI_DATA_DIR`. Tests that change it must restore the values and must never call `config.save()`.

To add a setting:

1. Add it with a default to `Config._SCHEMA`. The default's Python type decides how it is parsed.
2. Add the widget in `gui/settings_dialog.py` and read it back in `save_and_accept`.
3. Set its wording in `LABELS` and the text behind its (i) in `HELP` (`gui/info_icon.py` shows it). `HELP` is keyed by the *displayed* label, so changing a label means updating its `HELP` key.

OCR and engine `NAME` strings are saved in users' configs, so never rename them. Change `DISPLAY_NAMES` in `gui/ui_theme.py` instead.

App window themes are `APP_THEMES` in `gui/ui_theme.py`. Popup and overlay color presets are the separate `THEMES` in `gui/settings_dialog.py`.

### Screen coordinates

Screenshots (`mss`), saved regions and `InputLoop.get_mouse_pos()` use physical pixels. Qt geometry and `QCursor.pos()` use logical pixels. Convert with `physical_to_logical` (`gui/translate_overlay.py`), or windows land in the wrong place on scaled displays. `mss` monitor 0 is all screens combined, and real screens start at 1.
