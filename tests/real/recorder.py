"""Records a monitor or one window, every picture that is drawn (up to 60 a second), and saves them small enough to check each one.

    python -m tests.real.recorder monitor|window <number> <file> [left,top,right,bottom]

Runs as a program of its own, so that several can record at the same time. Stops when its input is closed. `load` reads a file."""
import ctypes
import pickle
import sys
import threading
import time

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
    with open(path, "rb") as f:
        return pickle.load(f)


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
    main()
