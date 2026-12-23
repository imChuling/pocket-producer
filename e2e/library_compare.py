"""Paired evaluation and separately requested listening coverage for R18."""

from collections import Counter
from pathlib import Path
import hashlib
import sys
import json
import numpy as np
from train_library import read, sm, lib
from recall_eval import pools, load_weights, resolve_artifact
from ranking.cross_role import _fit_rows, find_fits


def prior_hits(q, pool, prior, weights):
    # Vectorized R16 branch of R17. Use actual temporal eligibility for the
    # denominator. If no score can pass even at size 1, size cannot help.
    a = q["routed"]
    docs = [p["routed"] for p in pool]
    drum = np.array(["drums" in (q["instrument"], p["instrument"]) for p in pool])
    x = lib.batch(q["x"], [p["x"] for p in pool])
    ratio = prior.strength(prior.score(x, drum), drum, 8)
    if ratio.max() < 1:
        return []
    rows = _fit_rows(a, docs, weights, cross_recording=True)
    good = {r["id"] for r in rows}
    passed = [
        (-s, d["_id"])
        for s, d in zip(ratio, docs)
        if s >= max(1, len(rows) / 8) and d["_id"] in good
    ]
    return [i for _, i in sorted(passed)[:3]]


def evaluate(model, queries, candidates, n, limit):
    rng = np.random.default_rng(1701)
    weights = load_weights(resolve_artifact("artifacts/fusion-deploy/weights.json"))[
        "weights"
    ]
    counts = [Counter(), Counter()]
    diffs = {}
    manual = Counter()
    for q, neg, pos in pools(queries, candidates, n):
        present = neg[1:] + [pos] if pos else []
        rng.shuffle(present)
        rng.shuffle(neg)

        def ranking(items, compare=False):
            return [
                h["id"]
                for h in find_fits(
                    q["doc"],
                    [p["doc"] for p in items],
                    weights,
                    sketch=model,
                    compare_only=compare,
                )
            ]

        def both(items):
            return prior_hits(q, items[:limit], model.prior, weights), ranking(items)

        false = np.array(list(map(bool, both(neg))), int)
        hit = [0, 0]
        if pos:
            truth = pos["doc"]["_id"]
            outside = pos not in present[:limit]
            for j, results in enumerate(both(present)):
                hit[j] = int(truth in results)
                counts[j].update(
                    present=1,
                    correct_any=hit[j],
                    correct_first=int(truth in results[:1]),
                    offered=int(bool(results)),
                    outside=int(outside),
                    recovered=int(outside) * hit[j],
                )
            if n == 200:
                more = ranking(present, True)
                manual.update(
                    present=1,
                    top3=int(truth in more[:3]),
                    top12=int(truth in more),
                    extra=int(truth in more and not hit[1]),
                )
        for j, value in enumerate(false):
            counts[j].update(absent=1, false_any=int(value))
        diffs.setdefault(q["user"], np.zeros(4))[:] += [
            hit[1] - hit[0],
            int(bool(pos)),
            false[1] - false[0],
            1,
        ]
    blocks = np.array(list(diffs.values()))
    draws = blocks[rng.integers(len(blocks), size=(5000, len(blocks)))].sum(1)
    ci = (
        np.quantile(draws[:, ::2] / draws[:, 1::2], [0.025, 0.975], axis=0)
        .T.round(4)
        .tolist()
    )
    return dict(
        r17=counts[0],
        r18=counts[1],
        manual=manual,
        users=len(blocks),
        recall_ci=ci[0],
        false_ci=ci[1],
    )


def run(folder, extra, reserve, weights):
    model = sm.load_model(weights)
    print("sha256", hashlib.sha256(weights.read_bytes()).hexdigest())
    h, t, r = [
        read(p, extra, s)
        for p, s in [(folder, "test"), (extra, "transfer"), (reserve, "reserve")]
    ]
    combined = h + t + r
    for d in combined:
        d["routed"] = model.route(d["doc"])
        d["instrument"] = sm.instrument(d["routed"])
        d["doc"]["_descriptor"] = lib.describe(model, d["doc"])
    for name, q, c, n in [
        ("reserve32", r, h, 32),
        ("history32", h, h, 32),
        ("transfer32", t, t, 32),
        ("history100", h, h, 100),
        ("mixed200", combined, combined, 200),
    ]:
        print(name, json.dumps(evaluate(model, q, c, n, 100)), flush=True)


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
