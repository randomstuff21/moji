"""Records a monitor or one window, every picture that is drawn (up to 60 a second), and saves them small enough to check each one.

    python -m tests.real.recorder monitor|window <number> <file> [left,top,right,bottom]

Runs as a program of its own, so that several can record at the same time. Stops when its input is closed. `load` reads a file.

    python -m tests.real.recorder small <folder>...

makes the recordings of judged rounds about 20 times smaller, see `make_small`. They still show every fault, but only the full ones are
exact enough for the judge to decide."""
import ctypes
import json
import pickle
import sys
import threading
import time
from pathlib import Path

import cv2
import numpy as np

TILE = 40
WHOLE = 0.35    # more than this share of the tiles changed: the whole picture is kept, as a JPEG


def pack(picture, last, alpha):
    """What is needed to get this picture from the last one: None if it is the same."""
    if last is None or last.shape != picture.shape:
        return "whole", _shrink(picture, alpha), picture.shape
    height, width = picture.shape[:2]
    differs = picture.view(np.uint32)[..., 0] != last.view(np.uint32)[..., 0]
    if not differs.any():
        return None
    rows, columns = -(-height // TILE), -(-width // TILE)
    tiles = np.add.reduceat(np.add.reduceat(differs, range(0, height, TILE), axis=0, dtype=np.int32), range(0, width, TILE), axis=1)
    where = np.argwhere(tiles)
    if len(where) > WHOLE * tiles.size:
        return "whole", _shrink(picture, alpha), picture.shape
    return "tiles", [(int(r), int(c), picture[r * TILE:(r + 1) * TILE, c * TILE:(c + 1) * TILE].copy()) for r, c in where]


def _shrink(picture, alpha):
    if alpha:  # exactly as it is: most of it is empty
        return cv2.imencode(".png", picture, [cv2.IMWRITE_PNG_COMPRESSION, 1])[1]
    # With all colors: usually only every second pixel keeps its own, and the colored edges of small letters would look like a change
    return cv2.imencode(".jpg", picture[..., :3], [cv2.IMWRITE_JPEG_QUALITY, 95,
                                                   cv2.IMWRITE_JPEG_SAMPLING_FACTOR, cv2.IMWRITE_JPEG_SAMPLING_FACTOR_444])[1]


def pictures(frames):
    """Goes through a recording: (time, picture). The picture is only valid until the next one."""
    now = None
    for t, packed in frames:
        if packed is None:
            pass
        elif packed[0] == "whole":
            now = cv2.imdecode(packed[1], cv2.IMREAD_UNCHANGED)
            if now.shape[2] == 3:
                now = cv2.cvtColor(now, cv2.COLOR_BGR2BGRA)
        else:
            now = now.copy()
            for r, c, part in packed[1]:
                now[r * TILE:r * TILE + part.shape[0], c * TILE:c * TILE + part.shape[1]] = part
        yield t, now


def load(path):
    path = Path(path)
    if not path.exists() and path.with_suffix(".mp4").exists():
        return _from_film(path)
    with open(path, "rb") as f:
        return pickle.load(f)


FILM_EVERY = 1 / 31  # seconds between two pictures of a film, at least


def make_small(folder):
    """For a round that was judged: the game becomes a film with half of its pictures, and what Moji drew stays exactly as it was.
    The recording of the whole screen goes, unless there was a translation on another window."""
    folder = Path(folder)
    result = json.loads((folder / "result.json").read_text(encoding="utf-8"))
    _film(folder / "game.pkl")
    if result["pictures_on_windows"]:
        _film(folder / "screen.pkl")
    else:
        (folder / "screen.pkl").unlink(missing_ok=True)


def _film(path):
    if not path.exists():
        return
    film, times, size, last = None, [], None, 0.0
    frames = load(path)
    for i, (t, picture) in enumerate(pictures(frames)):
        if times and t - last < FILM_EVERY and i < len(frames) - 1:
            continue
        shape = picture.shape[:2]
        if film is None:
            size = shape
            film = cv2.VideoWriter(str(path.with_suffix(".mp4")), cv2.CAP_FFMPEG, cv2.VideoWriter_fourcc(*"mp4v"), 30, size[::-1])
        film.write(picture[..., :3].copy() if shape == size else cv2.resize(picture[..., :3], size[::-1]))
        times.append((t, *shape))
        last = t
    if film is None:
        return
    film.release()
    path.with_suffix(".json").write_text(json.dumps(times), encoding="utf-8")
    count = int(cv2.VideoCapture(str(path.with_suffix(".mp4"))).get(cv2.CAP_PROP_FRAME_COUNT))
    if count != len(times):
        raise RuntimeError(f"{path}: the film has {count} pictures instead of {len(times)}")
    path.unlink()


def _from_film(path):
    film, frames = cv2.VideoCapture(str(path.with_suffix(".mp4"))), []
    for t, height, width in json.loads(path.with_suffix(".json").read_text(encoding="utf-8")):
        there, picture = film.read()
        if not there:
            break
        if picture.shape[:2] != (height, width):
            picture = cv2.resize(picture, (width, height))
        frames.append((t, ("whole", _shrink(picture, False), (height, width, 4))))
    return frames


def main():
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
    ctypes.windll.kernel32.SetPriorityClass(ctypes.c_void_p(-1), 0x8000)  # above normal, so that no picture is missed
    from meikipop.screenshot.window_capture import Capture
    kind, number, path = sys.argv[1], int(sys.argv[2]), sys.argv[3]
    rect = tuple(map(int, sys.argv[4].split(","))) if len(sys.argv) > 4 else None
    capture = Capture(**{kind: number}, buffers=12)
    stop = threading.Event()
    threading.Thread(target=lambda: (sys.stdin.read(), stop.set()), daemon=True).start()
    print("ready", flush=True)
    frames, last, alpha = [], None, kind == "window" and rect == (0, 0, 0, 0)
    if alpha:
        rect = None
    while not stop.is_set():
        for shot in capture.each(rect):
            picture = np.frombuffer(shot.raw, np.uint8).reshape(shot.height, shot.width, 4)
            packed = pack(picture, last, alpha)
            frames.append((shot.taken_at, packed))
            last = picture
        time.sleep(0.002)
    capture.close()
    with open(path, "wb") as f:
        pickle.dump(frames, f, protocol=5)
    print("saved", flush=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["small"]:
        for name in sys.argv[2:]:
            make_small(name)
    else:
        main()
