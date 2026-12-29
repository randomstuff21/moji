"""Does everything on this PC that GitHub checks before it publishes a release. Must pass before a version tag is pushed.

    venv/Scripts/python -m tests.release_check            the last commit, about 2 minutes
    venv/Scripts/python -m tests.release_check main       another branch or commit

It works on a clean copy of that commit, as GitHub does, so a file that was never committed can't hide a problem. It publishes
nothing, pushes nothing and starts no window. GitHub also runs the offline translator's tests, which need Linux."""
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run(name, folder, *command):
    """Whether it worked. If it didn't, the end of what it said is shown."""
    began = time.perf_counter()
    env = {**os.environ, "PYTHONPATH": str(folder / "src"), "PYTHONUTF8": "1"}  # the copy's code, not the installed one
    done = subprocess.run(command, cwd=folder, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    text = done.stdout.decode("utf-8", "replace").strip().splitlines()
    print(f"{'PASS' if done.returncode == 0 else 'FAIL'}  {name}, {time.perf_counter() - began:.0f} s: {text[-1] if text else ''}", flush=True)
    if done.returncode:
        print("\n".join("      " + line for line in text[-60:]), flush=True)
    return done.returncode == 0


def version_and_notes(folder):
    version = re.search(r'^APP_VERSION = "(.+)"$', (folder / "src/meikipop/config/config.py").read_text(encoding="utf-8"), re.M)
    notes = folder / f"docs/release-notes/v{version[1]}.md" if version else None
    good = bool(notes and notes.is_file() and notes.stat().st_size)
    print(f"{'PASS' if good else 'FAIL'}  version and release notes: {notes.name if notes else 'no APP_VERSION'}"
          f"{'' if good else ' is missing or empty'}", flush=True)
    return good


def build(folder):
    return run("Windows build", folder, sys.executable, "-m", "PyInstaller", "meikipop.win.x64.spec", "--noconfirm")


def check_download(folder):
    download = folder / "Moji.windows.x64.zip"
    with zipfile.ZipFile(download, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(folder / "dist/Moji.exe", "Moji.exe")
        z.write(folder / "LICENSE", "LICENSE")
    return run("nothing personal in the download", folder, sys.executable, ".github/scripts/check_download.py", str(download))


def writable(function, path, _):
    os.chmod(path, stat.S_IWRITE)  # git's own files are read-only
    function(path)


def main(commit="HEAD"):
    def git(*command):
        return subprocess.run(["git", *command], cwd=ROOT, check=True, capture_output=True, text=True, encoding="utf-8").stdout.strip()
    commit = git("rev-parse", "--verify", commit + "^{commit}")
    print(f"Checking {git('log', '-1', '--format=%h %s', commit)}")
    if git("status", "--porcelain"):
        print("Note: there are changes that aren't committed. They are not part of this check.")
    top = Path(tempfile.mkdtemp(prefix="moji-release-"))
    folder = top / "moji"
    try:
        git("clone", "--quiet", "--no-checkout", str(ROOT), str(folder))
        subprocess.run(["git", "checkout", "--quiet", commit], cwd=folder, check=True)
        results = [version_and_notes(folder)]
        with ThreadPoolExecutor(2) as pool:
            # All tests in one go: one test file can break another
            tests = pool.submit(run, "all unit tests together", folder, sys.executable, "-m", "unittest", "discover", "-s", "tests")
            built = pool.submit(build, folder)
            results += [tests.result(), built.result()]
        results.append(results[-1] and check_download(folder))
    finally:
        shutil.rmtree(top, onexc=writable)
    print("\nPASS. The version tag may be pushed once GitHub's tests on main pass too." if all(results) else
          "\nFAIL. Don't push a version tag.")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:2]))
