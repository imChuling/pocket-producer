"""Freeze the temporal veto on development data only."""

import sys
from pathlib import Path
import json
import hashlib
import numpy as np
from train_entry import sm, design, load


def run(parts, prior, new):
    head = sm.load_model(prior).library.harmonic
    gain, lag, target, k = design(load(parts / "dev"), head)
    options = []
    for floor in (-2.0, -1.0, -0.5, -0.25, 0.0, 0.25, 0.5, 1.0, 2.0):
        chosen = np.where(gain >= floor, lag, 0)
        err = abs(chosen - target)
        keep = np.mean(err[k == 0] == 0)
        fixed = np.mean(err[(k == 1) | (k == 2)] <= 10)
        drift = np.mean(err[k >= 3])
        mae = np.mean(err[(k == 1) | (k == 2)])
        utility = 0.5 * (keep + fixed) - 0.01 * (mae + drift)
        options.append((utility, floor, keep, fixed, mae, drift))
        print(options[-1])
    peak = max(z[3] for z in options)
    best = max(z for z in options if z[3] >= 0.85 * peak)
    print("best", best)
    raw = json.loads(prior.read_text())
    raw["library"]["harmonic"]["melody"]["preserve"]["joint"]["entry"]["floor"] = best[
        1
    ]
    sm.Model(raw)
    new.write_text(json.dumps(raw, allow_nan=False))
    print(hashlib.sha256(new.read_bytes()).hexdigest())


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
