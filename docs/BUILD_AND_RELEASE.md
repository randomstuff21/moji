# Building, automatic tests and releases

## Windows app

To build the Windows exe, install PyInstaller first because it isn't in the venv by default:

```bash
venv/Scripts/python -m pip install pyinstaller
venv/Scripts/python -m PyInstaller meikipop.win.x64.spec --noconfirm --distpath dist/latest --workpath build/latest
```

The newest test build is always `dist/latest/Moji.exe`, so the user never has to look for it. Check it with `tests/start_safely.py`.

## Releases

**Before pushing a version tag, this must pass on the commit that gets the tag:**

```bash
venv/Scripts/python -m tests.release_check
```

It takes a clean copy of the last commit and does what GitHub does: checks the version and the release notes, runs all unit tests together, builds the Windows app, and looks for personal data in it with `check_download.py`. It pushes nothing. If something fails, fix it before pushing anything.

If publishing fails after the tag was pushed, the tag may be deleted and pushed again, but only while no release exists under it.

Pushing a `v*` tag publishes a release. Don't do that unless I ask. It needs a matching `APP_VERSION`, notes in `docs/release-notes/<tag>.md`, and a passed `main` run for that commit. `release.yml` then checks that run's zip for personal data and publishes that same zip. A `-` in the version makes it a pre-release. Push only that one tag: the local repo also has upstream's tags.

## Automatic tests on GitHub

- Every push to `main` runs all tests on Windows, only the offline translator tests on Linux, and builds the Windows app (`.github/workflows/main.yml`). It never publishes a release. If a test fails on Windows, its name is shown on the run's page, also without a sign-in.
- `TestOffline` is skipped on Windows, so a local run does not test `translate/offline.py`. The Linux job runs it and fails if any of it is skipped. Say so when you change that file. `tests/test_offline_windows.py` covers unpacking, starting and stopping on Windows with a pretend translator.
- Two tests in `tests/test_korean.py` (`test_korean_reaches_the_translator_with_spaces` and `test_says_when_the_engine_cannot_read_korean`) see the real windows of the PC. If one begins near the top left corner, such as at 26, 26, it cuts their pretend text and both fail with `어제 왜 전` and `화 안 받았어?`. That happened once on GitHub (2026-12-31). Moji is right to split text there. The tests should pretend that no window is open, but changing them needs the user's yes.
- After changing the offline translator, its engine or its model, start the `offline translator check` job by hand (Actions tab). It runs the real one through the built `Moji.exe` on a PC without a graphics card and reports the translations and times.
- Pull requests and releases are Windows only. The Linux and macOS build files are kept but unused.
