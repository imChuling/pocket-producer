"""Post-hoc stratification. Reference role is only used for counting."""

import sys
from pathlib import Path
from collections import Counter
import json
import numpy as np
from context_eval import sm, lib, read, draws, find_fits, load_weights, resolve_artifact


def run(folder, extra, reserve, new):
    w = load_weights(resolve_artifact("artifacts/fusion-deploy/weights.json"))[
        "weights"
    ]
    model = sm.load_model(new)
    h, t, r = [
        read(p, extra, s)
        for p, s in [(folder, "test"), (extra, "transfer"), (reserve, "reserve")]
    ]
    all_data = h + t + r
    for d in all_data:
        d["doc"]["_descriptor"] = lib.describe(model, d["doc"])
    for n, data in ((32, h), (100, h), (200, all_data)):
        c = Counter()
        rng = np.random.default_rng(1701)
        for q, neg, pos in draws(data, data, n, 16):
            group = neg[1:] + [pos] if pos else []
            rng.shuffle(group)
            rng.shuffle(neg)
            if not pos:
                continue
            hits = find_fits(q["doc"], [d["doc"] for d in group], w, sketch=model)
            key = "drum" if "drums" in (q["kind"], pos["kind"]) else "pitched"
            c[key] += 1
            c[key + "_hits"] += int(pos["doc"]["_id"] in [r["id"] for r in hits])
            c.update(row["sketch_basis"] for row in hits)
        print("roles" + str(n), json.dumps(c), flush=True)


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
