# meikipop/utils/slow_looks.py
"""For developers: which step of a look at the screen took long. Only with MOJI_TIMINGS set, and only numbers are written down."""
import functools
import os
import time

ON = "MOJI_TIMINGS" in os.environ
_steps = []


def timed(function):
    """Notes how long each call of it takes."""
    if not ON:
        return function

    @functools.wraps(function)
    def wrapper(*args, **kwargs):
        began, before = time.perf_counter(), len(_steps)
        try:
            return function(*args, **kwargs)
        finally:
            took = time.perf_counter() - began
            if took > 0.004:
                _steps.insert(before, (function.__name__, round(took * 1000)))
    return wrapper


def report(longer_than=0.05):
    """Prints the last look if it took that long."""
    if ON:
        total = next((ms for name, ms in _steps if name == "_tick"), 0)
        if total > longer_than * 1000:
            print(f"SLOW {time.perf_counter():.3f}", *(f"{name}={ms}" for name, ms in _steps), flush=True)
        _steps.clear()


def say(*what):
    """Any other number that helps to find out what happened."""
    if ON:
        print(f"{time.perf_counter():.3f}", *what, flush=True)
