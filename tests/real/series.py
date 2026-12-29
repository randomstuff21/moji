"""Many rounds in a row, then the finish line of docs/V0.3-PLAN.md over all of them.

    venv/Scripts/python -m tests.real.series --moji dist/latest/Moji.exe --rounds 20 --load --name final

Every language gets that many rounds, each a little different. The rounds need the second screen, so they run one after the other.
The judges only work with the recordings: they run beside them, with less priority, so that they don't slow down the game."""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import traceback
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from tests.real.play import OUTPUT, PARTS, ROOT

LONGEST = 10 * 60  # seconds for one round. It takes one or two minutes, so then it hangs


def judge(name, small):
    with open(OUTPUT / name / "judge.txt", "w", encoding="utf-8") as log:
        run = [sys.executable, "-X", "utf8", "-m"]
        judged = subprocess.run([*run, "tests.real.judge", str(OUTPUT / name), "-v"], cwd=ROOT, stdout=log, stderr=log, creationflags=0x4000)
        if small and not judged.returncode:
            subprocess.run([*run, "tests.real.recorder", "small", str(OUTPUT / name)], cwd=ROOT, stdout=log, stderr=log, creationflags=0x4000)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--moji", default="source")
    parser.add_argument("--rounds", type=int, default=1)
    parser.add_argument("--first", type=int, default=1, help="the seed of the first round")
    parser.add_argument("--languages", nargs="*", default=["zh_CN", "ja", "ko"])
    parser.add_argument("--parts", nargs="*", default=PARTS)
    parser.add_argument("--load", action="store_true")
    parser.add_argument("--whole-screen", action="store_true")
    parser.add_argument("--engine")
    parser.add_argument("--judges", type=int, default=3)
    parser.add_argument("--name", default="s")
    parser.add_argument("--keep", action="store_true", help="keep the full recordings, 1 GB a round, instead of small ones")
    args = parser.parse_args()
    judges, names, failed, pool = [], [], [], ThreadPoolExecutor(args.judges)
    if args.moji == "source":  # a copy, so that all rounds test the same code while somebody goes on working on it
        copy = OUTPUT / f"{args.name}-code"
        shutil.copytree(ROOT / "src", copy, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__", "*.egg-info"))
        args.moji = f"source:{copy}"

    def waiting():
        return [j for j in judges if not j.done()]
    for seed in range(args.first, args.first + args.rounds):
        for language in args.languages:
            name = f"{args.name}-{language}-{seed}"
            command = [sys.executable, "-X", "utf8", "-m", "tests.real.play", "--language", language, "--seed", str(seed), "--moji", args.moji,
                       "--name", name, "--parts", *args.parts] + ["--load"] * args.load + ["--whole-screen"] * args.whole_screen + \
                (["--engine", args.engine] if args.engine else [])
            try:
                played = subprocess.run(command, cwd=ROOT, capture_output=True, encoding="utf-8", timeout=LONGEST)
            except subprocess.TimeoutExpired:  # it was stopped, and everything it had started with it
                failed.append(name)
                print(name, "took too long and was stopped", flush=True)
                continue
            if played.returncode:
                failed.append(name)
                print(name, "could not be played:", played.stderr[-1500:], flush=True)
                continue
            names.append(name)
            while len(waiting()) >= args.judges:
                time.sleep(0.5)
            judges.append(pool.submit(judge, name, not args.keep))
    while waiting():
        time.sleep(0.5)
    summary(names, failed)


def summary(names, failed=()):
    results = {}
    for name in names:
        try:
            results[name] = json.loads((OUTPUT / name / "result.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            print(name, "could not be judged. See its judge.txt")
    problems = Counter()
    for name, r in results.items():
        counts = {k: len(v) for k, v in r["problems"].items()}
        problems.update(counts)
        print(f"{name}: {counts}, on windows {r['pictures_on_windows']} of {r['pictures_checked']}, {r['translated']}, frames {r['frames']}")
    print("\nAll together:", dict(problems), "| not played:", list(failed))
    for kind in ("plain", "fancy"):
        got, of = (sum(r["translated"][kind][i] for r in results.values()) for i in (0, 1))
        print(f"  translated, {kind}: {got} of {of} = {100 * got / max(of, 1):.1f}%")
    for kind in ("new_page", "visited_page", "single_line"):
        times = [t for r in results.values() for t in r[kind]]
        if times:
            print(f"  {kind}: median {np.median(times):.2f} s, 95 of 100 {np.percentile(times, 95):.2f} s, longest {max(times):.2f} s, {len(times)} times")
    gone = [r["left"][1] for r in results.values() if r["left"]]
    print(f"  old translations gone after at most {max(gone, default=0):.3f} s")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if sys.argv[1:2] == ["summary"]:
        summary(sys.argv[2:])
    else:
        try:
            main()
        except BaseException as e:  # also Ctrl+C: don't wait for the judges, they end together with this
            if not isinstance(e, SystemExit):
                traceback.print_exc()
            sys.stdout.flush()
            os._exit(e.code if isinstance(e, SystemExit) and isinstance(e.code, int) else 1)
