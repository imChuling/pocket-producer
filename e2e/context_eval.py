"""Exact paired automatic search, with temporal ablations and fixed users."""

import json
import hashlib
import sys
from collections import Counter
from pathlib import Path
import numpy as np
from train_context import read, sm, lib, allowed, pair_label
from recall_eval import pools, find_fits, load_weights, resolve_artifact


def draws(data, candidates, n, seed):
    if seed == 16:
        yield from pools(data, candidates, n)
        return
    rng = np.random.default_rng(seed)
    for q in data:
        pos, neg = [], []
        for d in candidates:
            if not allowed(q, d):
                continue
            label = pair_label(q, d)
            if label is not None:
                (pos if label else neg).append(d)
        if len(neg) >= n:
            yield (
                q,
                [neg[i] for i in rng.choice(len(neg), n, replace=False)],
                pos[rng.integers(len(pos))] if pos else None,
            )


def replay(data, peers, models, sizes, seed=16):
    weights = load_weights(resolve_artifact("artifacts/fusion-deploy/weights.json"))[
        "weights"
    ]
    indices = {}
    for key, m in models.items():
        if key in ("r18", "r19"):
            indices[key] = {
                d["doc"]["_id"]: dict(d["doc"], _descriptor=lib.describe(m, d["doc"]))
                for d in data + peers
            }
        else:
            indices[key] = indices["r19"]
    for n in sizes:
        rng = np.random.default_rng(1701)
        counts = {k: Counter() for k in models}
        blocks = {}
        for q, neg, pos in draws(data, peers, n, seed):
            present = neg[1:] + [pos] if pos else []
            rng.shuffle(present)
            rng.shuffle(neg)
            result = []
            reference_lengths = []
            for key, model in models.items():
                c = counts[key]

                def predict(group):
                    ids = [
                        r["id"]
                        for r in find_fits(
                            q["doc"],
                            [indices[key][d["doc"]["_id"]] for d in group],
                            weights,
                            sketch=model,
                        )
                    ]
                    if key == "r18":
                        reference_lengths.append(len(ids))
                    elif key == "r19" and model.library.reference_cuts is not None:
                        assert len(ids) <= reference_lengths.pop(0)
                    return ids

                false = bool(predict(neg))
                c.update(absent=1, false_any=int(false))
                hit = 0
                if pos:
                    hits = predict(present)
                    idx = pos["doc"]["_id"]
                    hit = int(idx in hits)
                    c.update(
                        present=1,
                        offered=int(bool(hits)),
                        correct_any=hit,
                        correct_first=int(idx in hits[:1]),
                    )
                result.append([hit, int(false)])
            a, b = result[:2]
            counts["r19"].update(gains=int(b[0] > a[0]), losses=int(b[0] < a[0]))
            blocks.setdefault(q["user"], np.zeros(4))[:] += [
                b[0] - a[0],
                int(bool(pos)),
                b[1] - a[1],
                1,
            ]
        values = np.array(list(blocks.values()))
        boot = values[rng.integers(len(values), size=(5000, len(values)))].sum(axis=1)
        ci = (
            np.quantile(boot[:, ::2] / boot[:, 1::2], [0.025, 0.975], axis=0)
            .T.round(4)
            .tolist()
        )
        yield n, dict(**counts, uploaders=len(values), recall_ci=ci[0], false_ci=ci[1])


def run(folder, extra, reserve, old, new):
    print("sha256", hashlib.sha256(new.read_bytes()).hexdigest())
    history, transfer, r = [
        read(p, extra, s)
        for p, s in [(folder, "test"), (extra, "transfer"), (reserve, "reserve")]
    ]
    mixed = history + transfer + r
    both = dict(r18=sm.load_model(old), r19=sm.load_model(new))
    if both["r19"].library.agreement is not None:
        songs = json.loads((folder.parent / "songs.json").read_text())
        for d in songs:
            idx = d["kind"] + str(d["id"])
            d.update(
                pack=str(d["id"]),
                digest=idx,
                doc=dict(
                    _id=idx,
                    type="audio",
                    user_edited_fields=["tags"],
                    tags=[d["kind"]],
                    representations=dict(
                        beat_frames=d["record"], audio_semantic=dict(vector=[1.0, 0.0])
                    ),
                ),
            )
        v, dr = ([d for d in songs if d["kind"] == k] for k in ("vocal", "drums"))
        for _, report in replay(v, dr, both, [16]):
            print("songs16", json.dumps(report), flush=True)
    stripped = sm.Model(json.loads(new.read_text()))
    stripped.library.context.refine = lambda *_: 0.0
    timing = sm.Model(json.loads(new.read_text()))
    timing.library.context.sequence_bonus = lambda *_: 0.0
    for name, q, p, sizes in [
        ("history", history, history, [32, 100]),
        ("transfer", transfer, transfer, [32]),
        ("reserve", r, history, [32]),
        ("mixed", mixed, mixed, [200]),
    ]:
        models = (
            both
            if both["r19"].library.reference_cuts is not None
            else dict(**both, no_refine=stripped, timing_only=timing)
        )
        for n, report in replay(q, p, models, sizes):
            print(name + str(n), json.dumps(report), flush=True)
    for n, report in replay(mixed, mixed, both, [32, 100, 200], seed=1909):
        print("repeat" + str(n), json.dumps(report), flush=True)


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
