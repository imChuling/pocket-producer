"""Optional R18 count bound, without changing any R19 parameters."""

import sys
import json
from pathlib import Path
from train_context import sm


def run(old, guarded, dest):
    first, second = [json.loads(p.read_text()) for p in (old, guarded)]
    assert all(first[k] == second[k] for k in first if k != "library")
    assert all(
        first["library"][k] == second["library"][k]
        for k in first["library"]
        if k != "cuts"
    )
    second["library"]["reference_cuts"] = first["library"]["cuts"]
    sm.Model(second)
    with dest.open("x") as f:
        json.dump(second, f, allow_nan=False)


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
