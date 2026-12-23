"""Single-conflict upper tails for full-size library calibration."""

from itertools import islice
from pathlib import Path
import json
import sys
import numpy as np
from train_library import read, sm, lib, design


def calibrate(folder, extra, blend, dest):
    obj = json.loads(blend.read_text())
    model = sm.Model(obj)
    dev = read(folder, extra, "dev")
    train = read(folder, extra, "train")
    x, y, keep = map(np.stack, zip(*islice(design(model, dev + train), len(dev))))
    scores = np.where(keep, model.library.blended(x, model.prior), -100)
    negatives = np.sort(scores[y == 0])
    print(
        "dev counts min/median/max",
        np.percentile((y == 0).sum(1), [0, 50, 100]),
        len(negatives),
    )
    cuts = []
    for n in (*lib.SIZES, 200):
        rank = int(0.08 * len(negatives) / n)
        cut = np.nextafter(negatives[-rank - 1], np.inf)
        cuts.append(float(max(cut, model.library.cutoff(n))))
    print("size corrected", cuts)
    obj["library"].update(extended=True, cuts=cuts)
    sm.Model(obj)
    with dest.open("x") as f:
        json.dump(obj, f, allow_nan=False)


if __name__ == "__main__":
    calibrate(*map(Path, sys.argv[1:]))
