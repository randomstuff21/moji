"""Pictures out of a recording: `python -m tests.real.show <round> <out.png> [seconds after the start ...]`, or one for each step."""
import json
import sys
from pathlib import Path

import cv2
import numpy as np

from tests.real.recorder import load, pictures


def main():
    folder, out, times = Path(sys.argv[1]), sys.argv[2], [float(v) for v in sys.argv[3:]]
    about = json.loads((folder / "about.json").read_text(encoding="utf-8"))
    start = about["steps"][0][0]
    if not times:
        times = [b[0] - start - 0.05 for b in about["steps"][1:]]
        print(*(f"{i}: {b[0] - start:.2f} {a[1]}" for i, (a, b) in enumerate(zip(about["steps"], about["steps"][1:]))), sep="\n")
    found, waiting, last = [], sorted(times), None
    for t, picture in pictures(load(folder / "screen.pkl")):
        while waiting and t - start > waiting[0]:
            found.append((waiting.pop(0), last if last is not None else picture))
        last = picture
        if not waiting:
            break
    found += [(t, last) for t in waiting]
    columns = 1 if len(found) == 1 else 2 if len(found) < 5 else 3
    width = 1920 // columns
    tiles = []
    for t, p in found:
        small = cv2.resize(p[..., :3], (width, width * p.shape[0] // p.shape[1]), interpolation=cv2.INTER_AREA).copy()
        cv2.putText(small, f"{t:.2f}", (8, 24), 0, 0.8, (255, 0, 255), 2)
        tiles.append(small)
    while len(tiles) % columns:
        tiles.append(np.zeros_like(tiles[0]))
    cv2.imencode(".png", np.vstack([np.hstack(tiles[i:i + columns]) for i in range(0, len(tiles), columns)]))[1].tofile(out)


if __name__ == "__main__":
    main()
