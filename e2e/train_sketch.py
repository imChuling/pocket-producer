"""Frozen cross-source proxy experiment. No cloud clients or audio writes."""

import argparse
import json
import hashlib
from pathlib import Path
from collections import Counter
from itertools import combinations

import numpy as np
from scipy.optimize import minimize
from scipy.special import expit
from sketch_data import labels, pair_label
from ranking import sketch_match as sm, part_match as pm
from ranking.beat_sync import decode_frames


def rows(folder, split):
    data = json.loads((folder / "index.json").read_text())
    for k in ("user", "pack", "digest"):
        assert not {x[k] for x in data if x["split"] == split} & {
            x[k] for x in data if x["split"] != split
        }
    return [
        dict(d, record=json.loads((folder / f"{d['id']}.json").read_text()))
        for d in data
        if d["split"] == split
    ]


def usable(data):
    result = []
    for d in data:
        f = decode_frames(d.pop("record"))
        x = sm.extract(f)
        y = pm.describe(f)
        if x is not None and y is not None:
            result.append(dict(d, x=x, y=y))
    return result


def allowed(a, b):
    return all(a.get(k) != b.get(k) for k in ("user", "kind", "pack", "digest"))


def fit(x, y):
    keep = np.isfinite(y)
    x, y = x[keep], y[keep]
    print("pairs", len(y), "positive", int(y.sum()))
    scale = x.std(0).clip(min=0.01)
    mean = x.mean(0)
    z = np.column_stack([(x - mean) / scale, np.ones(len(y))])
    weight = 0.5 / np.where(y, y.mean(), 1 - y.mean())

    def obj(w):
        v = z @ w
        loss = (weight * (np.logaddexp(0, v) - v * y)).mean() + 0.0005 * (w @ w)
        grad = z.T @ (weight * (expit(v) - y)) / len(y) + 0.001 * w
        return loss, grad

    res = minimize(obj, np.zeros(z.shape[1]), jac=True, method="L-BFGS-B")
    assert res.success
    w = res.x[:-1] / scale
    return [*w, res.x[-1] - w @ mean]


def train(data):
    x, y = [], []
    for a, b in combinations(data, 2):
        if not allowed(a, b):
            continue
        pulse, tonal = labels(a, b)
        drum = "drums" in (a["kind"], b["kind"])
        x.append(sm.compare(a["x"], b["x"]))
        y.append([pulse, None if drum else tonal])
    x, y = np.array(x), np.array(y, dtype=float)
    return dict(
        version=sm.VERSION,
        pulse=fit(x[:, : sm.PULSE], y[:, 0]),
        tonal=fit(x[:, sm.PULSE :], y[:, 1]),
        threshold=0.5,
        pitched_threshold=0.5,
    )


def pools(queries, candidates, n=8):
    rng = np.random.default_rng(16)
    for q in queries:
        pos, neg = [], []
        for c in candidates:
            if not allowed(q, c):
                continue
            lab = pair_label(q, c)
            if lab is not None:
                (pos if lab else neg).append(c)
        if len(neg) < n:
            continue
        off = [neg[i] for i in rng.choice(len(neg), n, replace=False)]
        yield q, off, pos[rng.integers(len(pos))] if pos else None


def scores(q, peers, model):
    x = np.stack([sm.compare(q["x"], p["x"]) for p in peers])
    percussion = np.array(["drums" in (p["kind"], q["kind"]) for p in peers])
    return model.score(x, percussion)


def evaluate(queries, candidates, m, v1, n=8):
    total = Counter()
    groups = {}
    for q, neg, pos in pools(queries, candidates, n):
        pool = neg + ([pos] if pos else [])
        drum = np.array(["drums" in (q["kind"], p["kind"]) for p in pool])
        s = m.strength(scores(q, pool, m), drum, n)
        row = Counter(absent=1, false_any=int(s[:n].max() >= 1))
        if pos:
            base = v1.score(pm.feature_grid([q["y"]], [c["y"] for c in pool]))[0]
            correct = s[-1] > s[1:n].max()
            accepted = s[1:].max() >= 1
            row.update(
                present=1,
                v1_first=int(base[-1] > base[1:n].max()),
                first=int(correct),
                offered=int(accepted),
                correct_offered=int(correct and accepted),
            )
        total.update(row)
        groups.setdefault(q["kind"], Counter()).update(row)
    return dict(total=total, by_query=groups)


def transfer(path):
    source = json.loads(path.read_text())
    for x in source:
        x.update(
            user="musdb/" + x["user"],
            pack=f"musdb/{x['id']}",
            digest=f"musdb/{x['id']}",
        )
    return usable(source)


def run(args):
    if args.action == "train":
        train_set = usable(rows(args.folder, "train"))
        dev = usable(rows(args.folder, "dev"))
        data = train(train_set)
        model = sm.Model(data)
        other = [q for q in dev if q["kind"] != "drums"]
        drums = [q for q in dev if q["kind"] == "drums"]
        data.update(train=len(train_set), dev=len(dev))
        for name, sets in [
            ("threshold", [(other, drums), (drums, other)]),
            ("pitched_threshold", [(other, other)]),
        ]:
            best = [
                scores(q, neg, model).max()
                for a, b in sets
                for q, neg, _ in pools(a, b)
            ]
            data[name] = float(
                np.nextafter(np.quantile(best, 0.95, method="higher"), 1.0)
            )
            print(name, data[name], len(best))
        with args.weights.open("x") as f:
            json.dump(data, f, allow_nan=False)
        return
    data = args.weights.read_bytes()
    m = sm.Model(json.loads(data))
    v1 = pm.Network(json.loads(args.v1.read_text()))
    test = usable(rows(args.folder, "test"))
    mus = transfer(args.songs)
    drums = [x for x in mus if x["kind"] == "drums"]
    voice = [x for x in mus if x["kind"] == "vocal"]
    instruments = [x for x in test if x["kind"] in ("guitar", "piano")]
    result = dict(
        sha256=hashlib.sha256(data).hexdigest(),
        test=len(test),
        transfer=Counter(x["kind"] for x in mus),
        fs=evaluate(test, test, m, v1),
        large=evaluate(test, test, m, v1, 32),
        songs=evaluate(voice, drums, m, v1),
        instruments=evaluate(instruments, drums, m, v1),
        pitched=evaluate(
            [x for x in test if x["kind"] != "drums"],
            [x for x in test if x["kind"] != "drums"],
            m,
            v1,
        ),
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=("train", "test"))
    p.add_argument("folder", type=Path)
    p.add_argument("weights", type=Path)
    p.add_argument("--v1", type=Path, default=Path(".local-models/part-match-v1.json"))
    p.add_argument("--songs", type=Path)
    run(p.parse_args())
