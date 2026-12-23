"""Conservative timing gate. No held-out input."""

import hashlib
import json
from pathlib import Path
import sys
import numpy as np
from train_melody import load, sections, sm, mf, hs


def run(parts, model, dest):
    head = sm.load_model(model).library.harmonic
    gains = []
    for _, (a, b, _) in sections(load(parts / "dev")):
        trial = hs.propose(
            head, hs.profile(a), hs.profile(b), a, b, head.melody.encode(a)
        )
        if trial:
            _, key, offset, _, _ = trial
            gains.append(mf.path(a, b, key, offset)[0])
    threshold = float(np.quantile(gains, 0.90, method="higher"))
    raw = json.loads(model.read_text())
    raw["library"]["harmonic"]["melody"]["threshold"] = threshold
    sm.Model(raw)
    dest.write_text(json.dumps(raw, allow_nan=False))
    print("synchronous dev", len(gains), threshold, sum(g > threshold for g in gains))
    print("frozen", hashlib.sha256(dest.read_bytes()).hexdigest())


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
