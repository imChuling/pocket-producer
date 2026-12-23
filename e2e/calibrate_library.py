"""Choose one constrained blend across all large-pool sizes on dev only."""

import json
from pathlib import Path
import sys
import numpy as np
from train_library import read, sm, lib, design


def calibrate(folder, extra, first, dest):
    obj = json.loads(first.read_text())
    model = sm.Model(obj)
    x, y, mask = map(np.stack, zip(*design(model, read(folder, extra, "dev"))))
    old = lib.legacy(x, model.prior)
    new = model.library.score(x)
    drum = x[..., 10]
    rng = np.random.default_rng(1818)
    trials = []
    for n in lib.SIZES:
        q, neg, pos = [], [], []
        for i, row in enumerate(y):
            zeros, ones = [np.flatnonzero(row == k) for k in [0, 1]]
            for _ in range(64):
                q.append(i)
                neg.append(np.resize(rng.permutation(zeros), n))
                pos.append(rng.choice(ones) if len(ones) else -1)
        trials.append((np.array(q), np.array(neg), np.array(pos)))
    options = []
    for mix in (0, 0.25, 0.5, 0.75, 1):
        for offset in (-1, -0.5, 0, 0.5, 1):
            scores = np.where(mask, mix * old + (1 - mix) * new + offset * drum, -100)
            cuts = []
            utilities = []
            for q, neg, pos in trials:
                maxima = scores[q[:, None], neg].max(1)
                cut = max(
                    cuts[-1] if cuts else -100,
                    np.nextafter(np.quantile(maxima, 0.92, method="higher"), np.inf),
                )
                cuts.append(float(cut))
                truth = scores[q, pos]
                foil = scores[q[:, None], neg[:, 1:]].max(1)
                hits = (truth >= cut) & (truth > foil)
                offered = np.maximum(truth, foil) >= cut
                utilities.append((2 * hits.astype(int) - offered)[pos >= 0].mean())
            options.append((float(np.mean(utilities)), mix, offset, cuts))
    for m in (0, 0.25, 0.5, 0.75, 1):
        print(max(a for a in options if a[1] == m))
    _, mix, offset, cuts = max(options)
    obj["library"].update(mix=mix, drum_offset=offset, cuts=cuts)
    sm.Model(obj)
    with dest.open("x") as f:
        json.dump(obj, f, allow_nan=False)


if __name__ == "__main__":
    calibrate(*map(Path, sys.argv[1:]))
