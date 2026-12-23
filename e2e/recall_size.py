"""Post-freeze development calibration for larger shortlists."""

import json
import sys
from pathlib import Path
from train_recall import gates, read, sm


def run(folder, extra, frozen, dest):
    data = json.loads(frozen.read_text())
    data["penalties"] = gates(read(folder, extra, "dev"), sm.Model(data), large=True)
    print(data["penalties"], flush=True)
    sm.Model(data)
    with dest.open("x") as f:
        json.dump(data, f, allow_nan=False)


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
