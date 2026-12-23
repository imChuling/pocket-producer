"""Post-hoc matched-risk diagnostic. Never output a deployable threshold."""

import json
import sys
from pathlib import Path
from functools import lru_cache

import numpy as np
from context_eval import read, draws, load_weights, resolve_artifact, lib, sm
from ranking.cross_role import _fit_rows, role, _frames

BUDGETS = (0.05, 0.08, 0.10)


def evaluate(data, candidates, n, model):
    w = load_weights(resolve_artifact("artifacts/fusion-deploy/weights.json"))[
        "weights"
    ]
    refs = {d["id"]: d for d in data + candidates}
    docs = {
        i: dict(model.route(r["doc"]), _descriptor=lib.describe(model, r["doc"]))
        for i, r in refs.items()
    }
    frames = {i: _frames(d) for i, d in docs.items()}
    context = model.library.context

    def shortlist(q, pool):
        _, scores = lib.retrieve(
            model, docs[q], (docs[r["id"]] for r in pool), role, compare_only=True
        )

        def bound(row):
            k, item = row
            if not context:
                return item.baseline
            return model.library.agreement.score(
                item.baseline, item.score + (0.45 if item.drum else 0.77)
            )

        return [
            (bound(z), int(z[0]), z[1])
            for z in sorted(scores.items(), key=bound, reverse=True)
        ]

    @lru_cache(maxsize=8000)
    def actual(q, k, item):
        rows = _fit_rows(docs[q], [docs[k]], w, cross_recording=True)
        if not rows:
            return -np.inf, -np.inf
        a, b = frames[q], frames[k]
        if context:
            s = model.library.agreement.score(
                item.baseline, item.score + context.refine(a, b, item.drum)
            )
            order = s
        else:
            s = item.baseline
            order = s + (0 if item.drum else model.library.bonus(a, b))
        return s, order + 0.1 * rows[0]["complement"]

    negatives = []
    queries = []
    for row, neg, pos in draws(data, candidates, n, 16):
        q = row["id"]
        peak = -np.inf
        for upper, k, item in shortlist(q, neg):
            if upper <= peak:
                break
            peak = max(peak, actual(q, k, item)[0])
        negatives.append(peak)
        if pos:
            queries.append((q, neg[1:] + [pos], pos["id"]))
    maxima = np.sort(negatives)[::-1]
    cuts = {r: np.nextafter(maxima[int(len(maxima) * r)], np.inf) for r in BUDGETS}
    hits = {r: 0 for r in BUDGETS}
    for q, pool, pos in queries:
        offers = []
        for upper, k, item in shortlist(q, pool):
            if upper < min(cuts.values()):
                break
            raw, order = actual(q, k, item)
            offers.append((-order, str(k), raw))
        offers.sort()
        for r, cut in cuts.items():
            hits[r] += int(str(pos) in [k for _, k, s in offers if s >= cut][:3])
    return dict(
        present=len(queries),
        absent=len(maxima),
        hits=hits,
        false_any={r: int((maxima >= cut).sum()) for r, cut in cuts.items()},
    )


def run(folder, extra, reserve, old, new):
    h, t, r = [
        read(p, extra, s)
        for p, s in [(folder, "test"), (extra, "transfer"), (reserve, "reserve")]
    ]
    mixed = h + t + r
    for n, data in ((32, h), (100, h), (200, mixed)):
        print(
            "matched" + str(n),
            json.dumps(
                {
                    k: evaluate(data, data, n, sm.load_model(p))
                    for k, p in [("r18", old), ("r19", new)]
                }
            ),
            flush=True,
        )


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
