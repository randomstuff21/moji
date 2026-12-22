"""Checks a finished Moji download before it is published. Stops the release if it holds anything personal.

Run from the repo root with Python 3.13 and PyInstaller: check_download.py Moji.windows.x64.zip
"""
import marshal
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from PyInstaller.archive.readers import CArchiveReader

PERSONAL_FILE = re.compile(r"(^|[\\/])(\.env|config\.ini|PROGRESS\.md|[^\\/]*\.(log|ini|pkl|db|sqlite3?|part))$", re.I)
HOME_FOLDER = re.compile(rb"[A-Za-z]:[\\/]{1,2}Users[\\/]{1,2}([^\\/\x00\"'\r\n]{1,40})[\\/]", re.I)
# People and machines that built the libraries Moji uses, and placeholders in their documentation
KNOWN_BUILDERS = {b"runneradmin", b"runner~1", b"qt", b"barney", b"<user>", b"containeradministrator"}
SECRET = re.compile(rb"AIza[0-9A-Za-z_-]{35}|gh[pousr]_[0-9A-Za-z]{36}|github_pat_\w{40,}|sk-[A-Za-z0-9_-]{32,}"
                    rb"|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}:fx"
                    rb"|eyJ[\w-]{20,}\.eyJ[\w-]{20,}\.[\w-]{20,}")


def main(download):
    problems = []
    tracked = subprocess.run(["git", "ls-files", "src"], capture_output=True, text=True, check=True).stdout.split("\n")
    source = {name.removeprefix("src/"): Path(name).read_bytes() for name in tracked if name}
    public = b"\n".join(source.values())

    with zipfile.ZipFile(download) as z:
        if sorted(z.namelist()) != ["LICENSE", "Moji.exe"]:
            problems.append(f"unexpected files in the zip: {z.namelist()}")
        folder = tempfile.mkdtemp()
        exe = CArchiveReader(z.extract("Moji.exe", folder))

    def look_inside(name, data):
        for match in HOME_FOLDER.finditer(data):
            if match[1].lower() not in KNOWN_BUILDERS:
                problems.append(f"{name}: a folder of a person named {match[1]!r}")
        for match in SECRET.finditer(data):
            if match[0] not in public:  # text that is already in the public source code is no secret
                problems.append(f"{name}: something that looks like a key or login ({match[0][:6]!r}...)")

    modules = 0
    for name, entry in exe.toc.items():
        path = name.replace("\\", "/")
        if PERSONAL_FILE.search(name):
            problems.append(f"personal file: {name}")
        if entry[-1] == "z":
            pyz = exe.open_embedded_archive(name)
            for module in pyz.toc:
                code = pyz.extract(module)
                if module.split(".")[0] == "meikipop":
                    modules += 1
                    base = module.replace(".", "/")
                    if f"{base}.py" not in source and f"{base}/__init__.py" not in source \
                            and not any(s.startswith(base + "/") for s in source):
                        problems.append(f"Moji code that isn't in the repo: {module}")
                if code is not None:
                    look_inside(module, marshal.dumps(code))
            continue
        data = exe.extract(name)
        if path.startswith("meikipop/") and data.replace(b"\r\n", b"\n") != source.get(path, b"").replace(b"\r\n", b"\n"):
            problems.append(f"differs from the repo or isn't in it: {name}")
        look_inside(name, data)

    if not modules:
        problems.append("Moji's own code wasn't found, so the check can't be trusted")
    for problem in sorted(set(problems)):
        print(f"::error::{problem}")
    print(f"Checked {len(exe.toc)} files and {modules} Moji modules: {len(set(problems))} problems")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
