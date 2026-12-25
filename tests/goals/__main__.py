"""Measures everything about Moji that can be measured, and prints the scorecard of GOALS.md. Windows only.

    venv\\Scripts\\python -m tests.goals                         everything, about 8 minutes
    ... --memory                                                also the memory, for 10 minutes
    ... --hour                                                  the same for one hour
    ... --only speed steady                                     only these parts, for a quick look. Not saved
    ... --vary 7 --texts my.json --scene-file my.py --groups my_lines.json    other texts and scenes. Not saved
    ... --note "what changed"                                   for the graph (default: the last commit)
    ... --add-review review.json                                put the reviewer's grade into the history
    ... --undone                                                the last measured change was undone: keep it out of the score
    ... --page                                                  only write GOALS.md's table and dist/results.html again

It opens a test window on the second screen (or the only one). Don't put anything on top of it. It never uses the mouse,
the keyboard or your settings. The history is in tests/goals/history.json, the graph is dist/results.html, and
everything else is in dist/goals and dist/verify."""
import tests  # first: a temporary settings folder, and hands off the mouse

import argparse
import json
import os
import re
import statistics
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from tests.goals import page, score

ROOT = Path(__file__).parents[2]
OUTPUT, VERIFY = ROOT / "dist" / "goals", ROOT / "dist" / "verify"
PYTHON = [sys.executable, "-W", "ignore", "-X", "utf8"]
PARTS = 4  # how many groups of tests run at the same time


def git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8").stdout.strip()


def say(text=""):
    print(text, flush=True)


class Step:
    """A program that runs in the background. Its output goes to a file, never to this window."""

    def __init__(self, name, *command, env=None):
        self.name, self.log, self.started = name, OUTPUT / f"{name}.txt", time.monotonic()
        with open(self.log, "w", encoding="utf-8") as out:
            self.process = subprocess.Popen([*PYTHON, *map(str, command)], cwd=ROOT, stdout=out, stderr=out, stdin=subprocess.DEVNULL,
                                            env={**os.environ, **(env or {})}, creationflags=subprocess.CREATE_NO_WINDOW)

    def wait(self, seconds):
        try:
            self.process.wait(seconds)
        except subprocess.TimeoutExpired:
            self.stop()
            say(f"  {self.name} took longer than {seconds / 60:.0f} minutes and was stopped")
        return self.text()

    def stop(self):
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(self.process.pid)], capture_output=True)  # only our own

    def text(self):
        return self.log.read_text(encoding="utf-8", errors="replace")


def read(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


# ---- the measurements. Each returns {item: (points, why)}, or score.UNSURE instead of the points ----

def on_screen(name, scenes, options, runs=1):
    saved = VERIFY / f"{name}.json"
    saved.unlink(missing_ok=True)
    step = Step(name, "-m", "tests.on_screen.check", *scenes, "--translator", "balanced", "--runs", runs, "--save", saved.name, *options)
    text = step.wait(90 + 75 * len(scenes) * runs)
    for line in text.splitlines():
        if re.match(r"(PASS|FAIL|UNSURE) +\w", line) or "not a fair" in line or "can't be trusted" in line:
            say("  " + line[:150])
    results = (read(saved) or {}).get("results", [])
    if len(results) < len(scenes) * runs:
        say(f"  it stopped too early. The reason is in {step.log}:\n    " + "\n    ".join(text.strip().splitlines()[-4:]))
    return results


def unsure(results, scenes):
    """The scenes that have no fair result."""
    return [s for s in scenes if not any(r["scene"] == s for r in results) or any(r["doubts"] for r in results if r["scene"] == s)]


def screen_part(wanted, options, talk):
    scenes = [s for s in score.SCENES if ("speed" in wanted and s in score.REGION_SCENES + score.FULL_SCENES) or
              ("steady" in wanted and s in sum(score.STEADY.values(), ())) or "look" in wanted]
    results = on_screen("scenes", scenes, options)
    if again := unsure(results, scenes):
        say(f"  again: {', '.join(again)}")
        results = [r for r in results if r["scene"] not in again] + on_screen("scenes-again", again, options)
    found, bad = {}, unsure(results, scenes)
    groups = {}
    if "speed" in wanted:
        found.update(score.speed(results, talk))
        groups.update(speed_region=score.REGION_SCENES, speed_full=score.FULL_SCENES)
    if "steady" in wanted:
        found.update(score.steadiness(results))
        groups.update(score.STEADY)
    if "look" in wanted:
        found.update(score.readability(results))
        groups["readable"] = scenes
    for item, needed in groups.items():
        if missing := [s for s in needed if s in bad]:
            found[item] = score.UNSURE, f"no fair result for {', '.join(missing)}"
    return found


def load_part(options):
    """The menu while a pretend game keeps the graphics card busy."""
    game = Step("load", "-m", "tests.goals.load")
    try:
        end = time.monotonic() + 40
        while "ready" not in game.text() and game.process.poll() is None and time.monotonic() < end:
            time.sleep(0.2)
        if "ready" not in game.text():
            return {i: (score.UNSURE, "the pretend game didn't start: " + game.text()[-200:]) for i in score.ITEMS if i.startswith("speed_load")}
        results = on_screen("menu-under-load", ["menu"], options, runs=2)
        frames = [float(x) for x in re.findall(r"^\d+\.\d$", game.text(), re.M)]
        crashed = game.process.poll() is not None
    finally:
        game.stop()
    if unsure(results, ["menu"]) or crashed:
        return {i: (score.UNSURE, "no fair result for the menu") for i in score.ITEMS if i.startswith("speed_load")}
    return score.under_load(results, statistics.median(frames) if frames else 0)


def accuracy_part(groups, entries):
    saved = OUTPUT / "accuracy.json"
    saved.unlink(missing_ok=True)
    step = Step("accuracy", "-m", "tests.goals.accuracy", *(("--groups", groups) if groups else ()))
    text = step.wait(300)
    lines = read(saved)
    if not lines:
        return {i: (score.UNSURE, text.strip()[-200:]) for i in ("reading", "translation")}
    say(text.rstrip())
    start = next((e["lines"] for e in entries if e.get("lines")), None) if not groups else None
    return score.accuracy(lines, start) | {"lines": {k: sum(x[k] for x in lines) for k in ("read_right", "says_it")}}


def look_part():
    text = Step("pictures", "-m", "tests.goals.pictures").wait(180)
    found = read(OUTPUT / "look.json")
    if not found or found["failed"]:
        say("  no pictures of the windows: " + text.strip()[-300:])
        return
    for line in found["cut_off"] + found["hard_to_read"]:
        say(f"  {line}")
    say(f"  {found['pictures']} pictures of the bar, Settings and the icon are in {OUTPUT / 'look'}")


def features_part():
    files = {g.feature: Path(__file__).parent / "features" / f"{g.feature}.py" for g in score.ITEMS.values() if g.feature}
    running = {name: Step(f"feature-{name}", "-m", "unittest", f"tests.goals.features.{name}") for name, file in files.items() if file.exists()}
    return score.features({name: passed(step.wait(180)) for name, step in running.items()})


def passed(text):
    """(tests that passed, all tests) from what unittest printed. A skipped test hasn't shown anything."""
    ran = re.search(r"^Ran (\d+) tests?", text, re.M)
    if not ran or not re.search(r"^(OK|FAILED)", text, re.M):
        return 0, max(1, int(ran[1]) if ran else 1)
    names = set(re.findall(r"^(?:FAIL|ERROR): (\S+)(?: \((\S+?)\))?", text, re.M))  # subtests of one test count once
    skipped = re.search(r"^(?:OK|FAILED).*skipped=(\d+)", text, re.M)
    return max(0, int(ran[1]) - len(names) - (int(skipped[1]) if skipped else 0)), int(ran[1])


def tests_part():
    names = sorted(f"tests.{f.stem}" for f in (ROOT / "tests").glob("test_*.py"))
    steps = [Step(f"tests-{n + 1}", "-m", "unittest", *names[n::PARTS]) for n in range(PARTS)]
    texts = [s.wait(400) for s in steps]
    ran = sum(int(m[1]) for t in texts if (m := re.search(r"^Ran (\d+) tests?", t, re.M)))
    failed = sorted({m for t in texts for m in re.findall(r"^(?:FAIL|ERROR): (\S+)", t, re.M)})
    fine = all(s.process.returncode == 0 for s in steps)
    why = f"{ran} tests, all pass" if fine else f"{ran} tests, failed: {', '.join(failed) or 'see dist/goals/tests-*.txt'}"
    return {"tests": (score.ITEMS["tests"].points if fine else 0.0, why)}


def crash_part():
    """Starts the whole app once, and looks for errors in everything that ran in this measurement."""
    text = Step("start", "tests/start_safely.py").wait(120)
    ok = "still running at the end: True" in text and "used the temporary folder: True" in text
    errors = [f"{log.stem}: {line.strip()[:120]}" for log in (OUTPUT / f"{n}.txt" for n in ("start", "scenes", "scenes-again", "menu-under-load"))
              if log.exists() for line in log.read_text(encoding="utf-8", errors="replace").splitlines()
              if re.search(r"Traceback|\b(ERROR|CRITICAL)\b|Fatal Python error", line)]
    why = "Moji starts and logs no error" if ok and not errors else ("" if ok else "Moji didn't start. ") + "; ".join(errors[:3])
    return {"crashes": (score.ITEMS["crashes"].points if ok and not errors else 0.0, why)}


def print_card(items, entry=None):
    say()
    for category, title in score.CATEGORIES.items():
        rows = {i: g for i, g in score.ITEMS.items() if g.category == category and i in items}
        if not rows:
            continue
        counted = [items[i][0] for i in rows if items[i][0] != score.UNSURE]
        say(f"{title:14}{sum(counted):5.1f} of {sum(g.points for g in rows.values()):g}")
        for i, goal in rows.items():
            points, why = items[i]
            say(f"   {' -- ' if points == score.UNSURE else f'{points:4.1f}'} /{goal.points:<4g}{goal.what}\n{'':13}{why[:170]}")
    if entry:
        say(f"\nTOTAL {entry['total']:.1f} of 100")


def main():
    parser = argparse.ArgumentParser(prog="python -m tests.goals", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--only", nargs="+", choices=list(score.CATEGORIES), metavar="PART", help=", ".join(score.CATEGORIES))
    parser.add_argument("--hour", action="store_true")
    parser.add_argument("--memory", action="store_true")
    parser.add_argument("--note")
    parser.add_argument("--vary", type=int, default=0)
    parser.add_argument("--texts")
    parser.add_argument("--scene-file")
    parser.add_argument("--groups")
    parser.add_argument("--add-review")
    parser.add_argument("--undone", action="store_true")
    parser.add_argument("--page", action="store_true")
    args = parser.parse_args()
    if sys.platform != "win32":
        sys.exit("This only works on Windows.")
    OUTPUT.mkdir(parents=True, exist_ok=True)
    VERIFY.mkdir(parents=True, exist_ok=True)
    if not args.page and not args.undone and not args.add_review:
        for name in ("start", "scenes", "scenes-again", "menu-under-load", "load"):
            (OUTPUT / f"{name}.txt").unlink(missing_ok=True)  # an error in the log of an earlier run says nothing about this one
    entries = score.load_history()
    now, commit, code = datetime.now().isoformat(timespec="minutes"), git("rev-parse", "--short", "HEAD"), score.code_of_moji()
    if args.page:
        page.write(entries)
        return
    if args.undone:
        if not entries or entries[-1]["kind"] != "measured":
            sys.exit("The last step in the history isn't a measurement.")
        entries[-1]["kind"] = "undone"
        score.save_history(entries)
        page.write(entries)
        say(f"Marked as undone: {entries[-1]['change']}")
        return
    if args.add_review:
        review = json.loads(Path(args.add_review).read_text(encoding="utf-8"))
        items = score.check_review(review, entries)
        by, total = score.totals(items)
        entries.append(dict(kind="review", time=now, commit=commit, code=code, change="Graded by the separate reviewer", total=total,
                            categories=by, items=items, problems=review["problems"], summary=review.get("summary", "")))
        score.save_history(entries)
        page.write(entries)
        say(f"The reviewer's grade: {total:.1f} of 100. It is in GOALS.md and {page.RESULTS}")
        return

    started, wanted = time.monotonic(), args.only or list(score.CATEGORIES)
    other = [x for name in ("texts", "scene_file") if (value := getattr(args, name)) for x in (f"--{name.replace('_', '-')}", os.path.abspath(value))]
    other += ["--vary", args.vary] if args.vary else []
    if args.texts:
        os.environ["MOJI_STAGE_OPTIONS"] = json.dumps(dict(texts=os.path.abspath(args.texts)))
    from tests.on_screen.stage import TALK
    items, lines = {}, None
    if any(g.category in wanted for g in score.ITEMS.values() if g.feature):
        items.update(features_part())
    if "look" in wanted:
        say("Pictures of Moji's own windows")
        look_part()
    if "accuracy" in wanted:
        say(f"Accuracy: reads and translates {'your' if args.groups else 'the fixed'} lines")
        found = accuracy_part(args.groups, entries)
        lines = found.pop("lines", None)
        items.update(found)
    if {"speed", "steady", "look"} & set(wanted):
        say("On the screen, with the Balanced translator. Leave the test window uncovered")
        if args.scene_file:
            on_screen("custom", ["custom"], other)
        items.update(screen_part(wanted, other, TALK))
    if "speed" in wanted:
        say("The same with a pretend game that keeps the graphics card busy")
        items.update(load_part(other))
    if "reliable" in wanted:
        say("All tests, and starting Moji")
        items.update(tests_part())
        items.update(crash_part())
        if args.hour or args.memory:
            minutes = 60 if args.hour else score.SOAK_MINUTES
            say(f"Memory: this takes {minutes} minutes")
            Step("soak", "-m", "tests.goals.soak", "--minutes", str(minutes)).wait((minutes + 15) * 60)
        items.update(score.memory(read(OUTPUT / "soak.json"), code))
    review = score.last_review(entries)
    for i, goal in score.ITEMS.items():  # the reviewer's points stay until the next review
        if goal.judged and goal.category in wanted:
            items[i] = (review["items"][i]["points"], "from the last review: " + review["items"][i]["why"]) if review else (0.0, "no review yet, so no points")
    items = {i: v for i, v in items.items() if score.ITEMS[i].category in wanted}
    missing = [i for i in score.ITEMS if i not in items or items[i][0] == score.UNSURE]
    if args.only or other or args.groups or missing:
        print_card(items)
        reason = "only a part was measured" if args.only else "these were other texts or scenes" if other or args.groups else \
            f"{', '.join(missing)} couldn't be measured fairly. Leave the test window uncovered and run it again"
        say(f"\nNot saved in the history: {reason}. ({(time.monotonic() - started) / 60:.0f} min)")
        sys.exit(1 if missing and not args.only else 0)
    kept = {i: dict(points=round(p, 2), why=why) for i, (p, why) in items.items()}
    by, total = score.totals(kept)
    changed = " (with changes that aren't committed)" if git("status", "--porcelain", "--", "src") else ""
    entries.append(dict(kind="measured", time=now, commit=commit + ("+" if changed else ""), code=code,
                        change=args.note or git("log", "-1", "--format=%s") + changed, total=total, categories=by, items=kept, lines=lines))
    before = next((e for e in reversed(entries[:-1]) if e["kind"] == "measured"), None)
    score.save_history(entries)
    page.write(entries)
    print_card(items, entries[-1])
    if before:
        moved = [(kept[i]["points"] - before["items"][i]["points"], i) for i in kept if abs(kept[i]["points"] - before["items"][i]["points"]) >= 0.05]
        say(f"Compared with the last time ({before['total']:.1f}): " + (", ".join(f"{i} {d:+.1f}" for d, i in sorted(moved)) or "nothing changed"))
    say(f"Saved. The graph: {page.RESULTS} ({(time.monotonic() - started) / 60:.0f} min)")


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    main()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0)
