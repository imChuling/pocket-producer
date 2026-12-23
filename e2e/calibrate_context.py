"""Dev only, on distinct annotated non-matches. No pool resizing."""

import sys
import json
import hashlib
from pathlib import Path
from itertools import product
import numpy as np
from train_context import read, mc, _frames


def run(folder, extra, old, out, dest):
    package = json.loads(old.read_text())
    obj = json.loads((out / "heads.json").read_text())
    model = mc.Context(dict(obj, mix=[0, 0, 0]))
    m, y, d, b, _, p, q, _ = np.load(out / "dev.npy").transpose(1, 0, 2)
    data = read(folder, extra, "dev") + read(folder, extra, "train")
    clips = [_frames(r["doc"]) for r in data]
    curves = [mc.accents(c) for c in clips]
    adjust = np.zeros_like(b)
    grid = list(
        product((0.25, 0.4, 0.55, 0.85), (-0.7, -0.5, -0.3, 0.0), (0.3, 0.75, 1.2))
    )
    # Exact near the decision boundary. Ignore provably distant scores.
    feasible = (m > 0) & np.isfinite(y)
    best = np.maximum.reduce([p + a * b + c * q + f * d for a, c, f in grid])
    for i, j in zip(*np.where(feasible & (best > 0))):
        adjust[i, j] = model.timing_bonus(curves[i], curves[j])
        if not d[i, j]:
            adjust[i, j] += model.sequence_bonus(clips[i], clips[j])
    print("temporal comparisons", np.sum(feasible & (best > 0)))
    options = []
    for mix in grid:
        a, c, f = mix
        s = np.where(m, p + a * b + c * q + f * d + adjust, -100)
        neg = np.sort(s[y == 0])
        hits = []
        cuts = []
        for n in (9, 16, 32, 64, 100, 200):
            cut = float(np.nextafter(neg[-int(0.075 * len(neg) / n) - 1], np.inf))
            assert cut > 0.77
            cuts.append(cut)
            ok = (s >= cut) & (y == 1)

            def mean_hit(mask):
                counts = ((y == 1) & mask).sum(1)
                hit = (ok & mask).sum(1) / np.maximum(counts, 1)
                return hit[counts > 0].mean()

            hits.append(
                0.6 * mean_hit(np.ones_like(m, bool))
                + 0.4 * mean_hit(np.arange(m.shape[1]) < len(m))
            )
        utility = np.average(hits, weights=[1, 1, 3, 2, 3, 2])
        options.append((utility, mix, cuts, hits))
    for row in sorted(options, reverse=True)[:4]:
        print(row)
    _, mix, cuts, _ = max(options)
    package["library"].update(cuts=cuts, context=dict(obj, mix=mix))
    with dest.open("x") as f:
        json.dump(package, f, allow_nan=False)
    print("sha256", hashlib.sha256(dest.read_bytes()).hexdigest())


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
