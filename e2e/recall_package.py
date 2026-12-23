"""Keep R16 for solitary auditions and large libraries. No training."""

import json
import sys
from pathlib import Path
from train_recall import sm


def package(old, new, dest):
    prior = json.loads(old.read_text())
    model = json.loads(new.read_text())
    for k in ["drum_axis", "drum_cutoff", "tonal"]:
        if model[k] != prior[k]:
            raise ValueError("Inconsistent routing or pitch coefficients")
    model["prior"] = prior
    sm.Model(model)
    with dest.open("x") as f:
        json.dump(model, f, allow_nan=False)


if __name__ == "__main__":
    package(*map(Path, sys.argv[1:]))
