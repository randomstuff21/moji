# meikipop/utils/timings.py
"""How long the latest readings and translations took. Only numbers, never what was read. For the problem report."""
import statistics
from collections import defaultdict, deque

_latest = defaultdict(lambda: deque(maxlen=300))


def note(what: str, seconds: float):
    _latest[what].append(seconds)


def latest(what: str, count: int) -> list:
    return list(_latest[what])[-count:] if what in _latest else []


def summary() -> list:
    """One line for each kind of work."""
    return [f"{what}: usually {statistics.median(times):.2f} s, longest {max(times):.2f} s ({len(times)} times)"
            for what, times in ((w, list(t)) for w, t in list(_latest.items())) if times]


def forget():
    _latest.clear()
