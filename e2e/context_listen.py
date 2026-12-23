"""Manual coverage. These listening lists cannot create a project or count as proposals."""

import sys
from pathlib import Path
from collections import Counter
import json
import numpy as np
from context_eval import read, sm, lib, draws, load_weights, resolve_artifact, find_fits


def run(folder, extra, reserve, old, new):
    weights = load_weights(resolve_artifact("artifacts/fusion-deploy/weights.json"))[
        "weights"
    ]
    h, t, r = [
        read(p, extra, s)
        for p, s in [(folder, "test"), (extra, "transfer"), (reserve, "reserve")]
    ]
    all_data = h + t + r
    for name, path in (("r18", old), ("r19", new)):
        model = sm.load_model(path)
        index = {
            d["id"]: dict(d["doc"], _descriptor=lib.describe(model, d["doc"]))
            for d in all_data
        }
        assert len(index) == len(all_data)
        for n, data in ((100, h), (200, all_data)):
            rng = np.random.default_rng(1701)
            c = Counter()
            for q, neg, pos in draws(data, data, n, 16):
                shown = neg[1:] + [pos] if pos else []
                rng.shuffle(shown)
                rng.shuffle(neg)
                if not pos:
                    continue
                hits = find_fits(
                    q["doc"],
                    [index[d["id"]] for d in shown],
                    weights,
                    sketch=model,
                    compare_only=True,
                )
                assert len(hits) <= 12 and all(not d["can_pair"] for d in hits)
                ids = [d["id"] for d in hits]
                truth = pos["doc"]["_id"]
                c.update(
                    n=1,
                    first=int(truth in ids[:1]),
                    top3=int(truth in ids[:3]),
                    top12=int(truth in ids),
                )
            print(name + str(n), json.dumps(c), flush=True)


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
