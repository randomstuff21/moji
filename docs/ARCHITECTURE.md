# How Moji is built

Paths below are relative to `src/meikipop/`.

Translate mode has its own file: [TRANSLATE_MODE.md](TRANSLATE_MODE.md).

## Lookup pipeline

`main.py:run_gui` builds every component around one `SharedState`. Each stage is a daemon thread, connected by `LatestValueQueue` (`utils/lastest_queue.py`, sic). It holds one value: new items replace unprocessed ones, and `trigger()` re-delivers the last one.

```
ScreenManager -> ocr_queue -> OcrProcessor -> hit_scan_queue -> HitScanner -> lookup_queue -> Lookup -> Popup
```

- Moving the mouse re-runs only the hit scan on the last OCR result, not OCR. One exception: if the hotkey is down and nothing is under the resting mouse, `HitScanner` OCRs a small area around it once (`ocr/nearby.py`). This is only for providers with `runs_locally = True`, so online engines never get extra screenshots.
- In auto-scan mode, `OcrProcessor` sets `screenshot_trigger_event` after each scan to keep the loop going.
- Never touch widgets from a worker thread. Workers call `Popup.set_latest_data`, and the popup polls it on the Qt main thread.
- The popup holds `shared_state.screen_lock` while visible, so Moji can't screenshot its own popup.
- On shutdown, `run_gui` sets `running = False` and wakes every queue. A new thread that blocks needs a wake-up there too.

## OCR providers

`OcrProcessor` finds any package in `ocr/providers/` whose `__init__.py` exports an `OcrProvider` subclass. `ocr/providers/dummy/` is the template and `docs/CUSTOM_OCR_PROVIDER.md` (in the repo root, not `src/meikipop/`) is the guide.

- The saved engine loads on a background thread (`OcrProcessor._load`), so `ocr_backend` is `None` until it is ready. A fallback is never written to `config.ocr_provider`.
- A provider that needs files downloads them in `prepare()`. Screen AI is pinned: update its version, package ids and SHA-256s together. A copy in `~/.config/screen_ai` wins over the downloaded one.
- Boxes are 0 to 1 with **center** coordinates.
- Providers that return lines should use `group_lines_into_paragraphs` from `ocr/providers/postprocessing.py`. Keep only lines that pass its `is_wanted`, and keep the spaces between words when `is_korean`. Both count Korean only in translate mode: lookup is Japanese only.
- Screen AI takes the spaces in Korean for the end of a line. `join_korean_words` puts such rows together again.
- Over a moving picture, Screen AI sometimes reads a short word upside down (오늘은 becomes 긍륵어, with an angle of 180 degrees). In translate mode only that row is read once more, which takes about 40 ms (`_read_turned_rows_again`).
- OCR libraries print a lot. Never redirect outputs 1 and 2 while other threads may print: in a real Windows console that raises an error, and elsewhere the output is lost. Every program that loads an engine calls `keep_own_output` (`utils/logger.py`) first. On Windows, Screen AI has outputs of its own and gets a silent one while it loads (`muted_library`).
- `reads_korean = False` (Meiki, Mida) makes translate mode say so. Those engines turn Korean into nonsense Japanese.
- Add a new provider to `datas` and `hiddenimports` in every PyInstaller spec, or it will be missing from the exe.

## Dictionary

- `dictionary/customdict.py` reads `dictionary.pkl`. `scripts/build_dictionary.py` and both Yomitan importers write it. A format change must be made in all four.
- If the file is missing, `gui/dictionary_setup.py` downloads the pinned copy from this fork's `dictionary-YYYY-MM-DD` release and checks its SHA-256 before opening it. A `dictionary.pkl` the user built or imported is never checked or replaced.
- `normalize_long_vowels` in `dictionary/lookup.py` fixes OCR misreading ー. Translate mode uses it too.
- `config.popup_layout` picks the popup renderer: `yomitan` (default, `gui/entry_render.py`) or `classic` (in `gui/popup.py`). Only `classic` shows formatting from `import-yomitan-dict-html`, because `yomitan` escapes HTML.

## Settings

`config` is a singleton that loads `config.ini` on import, from `%LOCALAPPDATA%\meikipop\` on Windows or from the folder in `MOJI_DATA_DIR`. Tests that change it must restore the values and must never call `config.save()`.

To add a setting:

1. Add it with a default to `Config._SCHEMA`. The default's Python type decides how it is parsed.
2. Add the widget in `gui/settings_dialog.py` and read it back in `save_and_accept`.
3. Set its wording in `LABELS` and the text behind its (i) in `HELP` (`gui/info_icon.py` shows it). `HELP` is keyed by the *displayed* label, so changing a label means updating its `HELP` key.

OCR and engine `NAME` strings are saved in users' configs, so never rename them. Change `DISPLAY_NAMES` in `gui/ui_theme.py` instead.

App window themes are `APP_THEMES` in `gui/ui_theme.py`, together with the font, the corners (`CONTROL_RADIUS`, `CARD_RADIUS`) and the button and menu styles that every window shares. New users get the theme "Moji", and popup colors with the same name. A settings file without a theme means "System", and one without popup colors means the old gray ones (`_OLD_POPUP_COLORS`), so nobody's colors change. The small line icons are drawn in `gui/symbols.py`. `scripts/draw_icons.py` makes the app icon from `scripts/icon.svg`, with its own drawing up to 24 pixels.

Everyday settings are on General, Translate, Look Up Words and Shortcuts. Anything that most people never need goes on Advanced.

Popup and overlay color presets are the separate `THEMES` in `gui/settings_dialog.py`.

## Problem report

Settings > About saves a zip (`utils/problem_report.py`) with the log, the settings and how long things took (`utils/timings.py`, only numbers). It is never sent anywhere. A new setting that holds something private must be added to `PRIVATE` there. A picture of the screen is only added if the user ticks the box.

## Screen coordinates

Screenshots (`mss`), saved regions and `InputLoop.get_mouse_pos()` use physical pixels. Qt geometry and `QCursor.pos()` use logical pixels. Convert with `physical_to_logical` (`gui/translate_overlay.py`), or windows land in the wrong place on scaled displays. `mss` monitor 0 is all screens combined, and real screens start at 1.
