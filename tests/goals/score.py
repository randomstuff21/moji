"""The scorecard: how many points each goal is worth and how they are worked out. GOALS.md explains it in words.

The targets and points below belong to the user. Never lower a target, and never take a scene, line or test out of a
measurement, to get a better score."""
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).parent
HISTORY, GOALS = HERE / "history.json", HERE.parents[1] / "GOALS.md"
CATEGORIES = {"speed": "Speed", "steady": "Steadiness", "accuracy": "Accuracy", "ease": "Ease of use", "look": "Look",
              "features": "Features", "reliable": "Reliability"}
REGION_SCENES = ("subtitles", "korean_captions", "chinese_captions", "game")
FULL_SCENES = ("movie", "screen")
STEADY = {"steady_menu": ("many_labels",), "steady_video": ("still", "subtitles", "movie"), "steady_scroll": ("scrolling",),
          "steady_move": ("moving_window",), "steady_cover": ("covered",)}
SCENES = tuple(dict.fromkeys((*REGION_SCENES, *FULL_SCENES, *(s for group in STEADY.values() for s in group))))
SMALLEST_TEXT, CONTRAST = 12, 4.5
SOAK_MINUTES = 10  # it was 60 until the user chose a shorter run on 25 December 2026. The limit in MB is the same
UNSURE = "not measured"  # an item with this has no result, which is not the same as 0 points


@dataclass(frozen=True)
class Goal:
    category: str
    points: float
    what: str
    judged: bool = False   # only the reviewer can give points for it
    feature: str = ""      # features/<this>.py tests it. Without that file it isn't built


ITEMS = {
    "speed_region": Goal("speed", 7, "New subtitles and dialogue in a region in under 0.4 s"),
    "speed_full": Goal("speed", 6, "New subtitles and dialogue in Full Screen in under 0.6 s"),
    "speed_load_first": Goal("speed", 4, "Under heavy graphics load: a menu's first translation in 1 s"),
    "speed_load_all": Goal("speed", 4, "Under heavy graphics load: the whole menu in 2 s"),
    "speed_load_seen": Goal("speed", 4, "Under heavy graphics load: a menu seen before in 0.3 s"),
    "steady_menu": Goal("steady", 4, "Animated menu with 36 labels: nothing flickers, disappears or stays behind"),
    "steady_video": Goal("steady", 4, "Video and subtitles: the same"),
    "steady_scroll": Goal("steady", 4, "Scrolling: the same"),
    "steady_move": Goal("steady", 4, "A window that is moved: the same"),
    "steady_cover": Goal("steady", 4, "A window on top, and other tabs: the same"),
    "reading": Goal("accuracy", 5, "Text is read exactly right (137 fixed lines)"),
    "translation": Goal("accuracy", 10, "Translations say the right thing (the same lines)"),
    "two_clicks": Goal("ease", 5, "A new user starts translating in two clicks", feature="two_clicks"),
    "labels": Goal("ease", 3, "A newcomer understands every label", judged=True),
    "guide": Goal("ease", 3, "A short first-time guide", feature="guide"),
    "presets": Goal("ease", 4, "Presets for Game, Subtitles, Manga and Reading", feature="presets"),
    "matches": Goal("look", 4, "Translations match the screen around them", judged=True),
    "readable": Goal("look", 3, "Translations are always readable"),
    "clean": Goal("look", 3, "Settings and bar are clean and modern in every theme at 100%, 125% and 150%", judged=True),
    "bar_drag": Goal("features", 2, "The bar can be dragged anywhere and remembers its place", feature="bar_drag"),
    "bar_opacity": Goal("features", 1, "Bar opacity from 10% to 100%", feature="bar_opacity"),
    "follow_window": Goal("features", 2.5, "Follow one window", feature="follow_window"),
    "peek": Goal("features", 2.5, "Hold a key to see the original and look up Japanese words", feature="peek"),
    "icon": Goal("features", 2, "New icon: 文 in front of a purple moon, clear at 16 pixels", feature="icon"),
    "tests": Goal("reliable", 2, "All tests pass"),
    "crashes": Goal("reliable", 1, "Moji starts, and nothing crashes or logs an error"),
    "memory": Goal("reliable", 2, "Memory stays steady"),
}
assert sum(g.points for g in ITEMS.values()) == 100


def code_of_moji():
    """Changes when any file of the app changes."""
    source, found = HERE.parents[1] / "src", hashlib.sha256()
    for file in sorted(source.rglob("*.py")):
        found.update(file.relative_to(source).as_posix().encode() + file.read_bytes().replace(b"\r\n", b"\n"))
    return found.hexdigest()[:12]


def none_allowed(points, wrong, total):
    """For goals that allow no mistake at all: with even one, half of the points at most."""
    if not total:
        return 0.0
    return points if not wrong else points / 2 * max(0.0, 1 - wrong / total)


def _median(values):
    values = sorted(values)
    return values[len(values) // 2] if values else None


def _waits(results, scenes, only=None):
    """How long every text in these scenes waited. None: it never got its translation. A line that is written word by
    word or letter by letter counts from its last letter: before that, nobody can translate it."""
    waits = []
    for r in results:
        if r["scene"] in scenes:
            wanted = (lambda text: text in only) if only and r["scene"] == "game" else (lambda text: True)
            waits += [s for text, _, s, what in r["delays"] if wanted(text) and what == "whole text"]
            waits += [None for kind, _, _, text in r["found"] if kind == "missing" and wanted(text)]
    return waits


def _in_time(points, waits, limit):
    done = [w for w in waits if w is not None]
    if not waits:
        return 0.0, "nothing was measured"
    good = sum(w < limit for w in done)
    never = len(waits) - len(done)
    return points * good / len(waits), (f"{good} of {len(waits)} in time" + (f", median {_median(done):.2f} s, longest {max(done):.2f} s" if done else "")
                                        + (f", {never} never came" if never else ""))


def speed(results, talk):
    region, full = _waits(results, REGION_SCENES, talk), _waits(results, FULL_SCENES)
    return {"speed_region": _in_time(ITEMS["speed_region"].points, region, 0.4),
            "speed_full": _in_time(ITEMS["speed_full"].points, full, 0.6)}


def under_load(results, frames):
    """The menu scene shows two new pages and then both again."""
    first, new, seen = [], [], []
    for r in results:
        texts = [(t, s) for _, t, s, _ in r["delays"]] + [(t, None) for kind, t, _, _ in r["found"] if kind == "missing"]
        visits = {}
        for t, s in texts:  # all labels of a page appear at the same moment
            key = next((k for k in visits if abs(k - t) < 1), t)
            visits.setdefault(key, []).append(s)
        for n, t in enumerate(sorted(visits)):
            waits = visits[t]
            (new if n < 2 else seen).extend(waits)
            if n < 2:
                first.append(min((w for w in waits if w is not None), default=None))
    game = f". The pretend game ran at {frames:.0f} pictures per second" if frames else ""
    found = {"speed_load_first": _in_time(ITEMS["speed_load_first"].points, first, 1.0),
             "speed_load_all": _in_time(ITEMS["speed_load_all"].points, new, 2.0),
             "speed_load_seen": _in_time(ITEMS["speed_load_seen"].points, seen, 0.3)}
    return {k: (p, why + game) for k, (p, why) in found.items()}


def steadiness(results):
    found = {}
    for item, scenes in STEADY.items():
        some = [r for r in results if r["scene"] in scenes]
        count = {name: sum(r[key] for r in some) for name, key in
                 (("flickers", "flickers"), ("changed", "changed"), ("left behind", "left_behind"), ("missing", "missing"))}
        texts = sum(r["texts"] for r in some)
        why = ", ".join(f"{n} {name}" for name, n in count.items() if n) or "no problem"
        found[item] = none_allowed(ITEMS[item].points, sum(count.values()), texts), f"{why}, {texts} texts"
    return found


def accuracy(lines, start=None):
    """Lower than at the start is never all right, so that gives half of the points at most."""
    found = {}
    for item, key, name in (("reading", "read_right", "read exactly right"), ("translation", "says_it", "translated right")):
        good, points = sum(x[key] for x in lines), ITEMS[item].points
        score, why = points * good / len(lines) if lines else 0.0, f"{good} of {len(lines)} lines {name}"
        if start and good < start[key]:
            score, why = score / 2, f"{why}. WORSE than the {start[key]} at the start"
        found[item] = score, why
    return found


def readability(results):
    shown = [x for r in results for x in r["readable"]]
    low = [x for x in shown if x[1] < CONTRAST]
    small, over = [x for x in shown if x[2] < SMALLEST_TEXT], [x for x in shown if x[3]]
    bad = {(x[0], x[1], x[2]) for x in low + small + over}
    why = f"{len(shown)} translations: {len(low)} with weak contrast, {len(small)} too small, {len(over)} on top of another one"
    return {"readable": (none_allowed(ITEMS["readable"].points, len(bad), len(shown)), why)}


def features(runs):
    """runs: {feature: (tests that passed, all tests)} from the files in features/."""
    found = {}
    for item, goal in ITEMS.items():
        if goal.feature:
            good, all_tests = runs.get(goal.feature, (0, 0))
            found[item] = (goal.points * good / all_tests, f"{good} of {all_tests} tests pass") if all_tests else (0.0, "not built")
    return found


def memory(soak, code):
    if not soak or soak["minutes"] < SOAK_MINUTES:
        return {"memory": (0.0, f"no run of {SOAK_MINUTES} minutes yet (--memory)")}
    why = f"{soak['minutes']:.0f} minutes, {soak['translations']} translations: Moji {soak['moji_growth']:+.0f} MB, translator {soak['model_growth']:+.0f} MB"
    if soak.get("errors"):
        why += f", {len(soak['errors'])} errors"
    if soak.get("code") != code:
        why += ". From older code: run it again before a review"
    return {"memory": (ITEMS["memory"].points if soak["steady"] else 0.0, why)}


# ---- history and review ----

def load_history():
    return json.loads(HISTORY.read_text(encoding="utf-8")) if HISTORY.exists() else []


def save_history(entries):
    HISTORY.write_text(json.dumps(entries, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")


def last_review(entries):
    return next((e for e in reversed(entries) if e["kind"] == "review"), None)


def totals(items):
    by = {c: round(sum(items[i]["points"] for i, g in ITEMS.items() if g.category == c), 1) for c in CATEGORIES}
    return by, round(sum(items[i]["points"] for i in ITEMS), 1)


def check_review(review, entries):
    """Returns the items of a review, or stops with what is wrong with it."""
    measured = next((e for e in reversed(entries) if e["kind"] == "measured"), None)
    if not measured:
        raise SystemExit("Measure first: python -m tests.goals")
    given, items, wrong = review.get("items", {}), {}, []
    for name, goal in ITEMS.items():
        points, evidence = given.get(name, {}).get("points"), str(given.get(name, {}).get("evidence", "")).strip()
        if not isinstance(points, (int, float)):
            wrong.append(f"{name}: no points")
            continue
        most = goal.points if goal.judged else measured["items"][name]["points"]
        if not 0 <= points <= most + 0.05:
            wrong.append(f"{name}: {points} points, but {'it was measured at' if not goal.judged else 'there are only'} {most:.1f}")
        if len(evidence) < 15:
            wrong.append(f"{name}: no evidence, so no points")
        items[name] = dict(points=round(float(points), 2), why=evidence)
    wrong += [f"{name}: there is no such item" for name in given if name not in ITEMS]
    if not review.get("problems"):
        wrong.append("the list of the biggest problems is missing")
    if wrong:
        raise SystemExit("This review can't be used:\n  " + "\n  ".join(wrong))
    return items
