"""Train only on local R16 fit/dev and R15 fit features."""

import json
import sys
from pathlib import Path
import numpy as np
from train_recall import read, sm, role, pair_label, allowed
from train_sketch import fit
from train_part_match import load
from ranking import library_match as lib
from tools.part_evidence import _frames


def contrasts(songs):
    for _, pairs in songs.values():
        rows = []
        for pair in pairs:
            for i in range(2):
                voice = _frames(pair[i][0])
                rows.append(
                    [lib.motion(voice, _frames(pair[j][1])) for j in (i, 1 - i)]
                )
        yield np.asarray(rows)


def design(model, data):
    docs = [model.route(d["doc"]) for d in data]
    kinds = [sm.instrument(d) for d in docs]
    xs = [lib.describe(model, d) for d in docs]
    for i, q in enumerate(data):
        lab = np.array(
            [pair_label(q, d) if allowed(q, d) else None for d in data], float
        )
        mask = np.array(
            [
                not (
                    (kinds[i] and kinds[i] == kind)
                    or role(docs[i]) == role(d) == "voice"
                )
                for kind, d in zip(kinds, docs)
            ]
        )
        drum = ["drums" in (kinds[i], k) for k in kinds]
        yield lib.evidence(model, xs[i], xs, drum), lab, mask


def train(folder, extra, parts, old, dest):
    obj = json.loads(old.read_text())
    m = sm.Model(obj)
    x, y, mask = map(np.stack, zip(*design(m, read(folder, extra, "train"))))
    idx = np.triu(mask, 1)
    gate = fit(x[idx], y[idx])
    print("gate", gate)
    dev = read(folder, extra, "dev")
    rng = np.random.default_rng(1801)
    maxima = {n: [] for n in lib.SIZES}
    for x, y, mask in design(m, dev):
        scores = np.where(mask, x @ np.array(gate[:-1]) + gate[-1], -100)[y == 0]
        for n, values in maxima.items():
            if not len(scores):
                continue
            values.extend(
                [
                    rng.choice(scores, min(n, len(scores)), replace=False).max()
                    for _ in range(64)
                ]
            )
    cuts = np.maximum.accumulate(
        [
            np.nextafter(np.quantile(v, 0.92, method="higher"), np.inf)
            for v in maxima.values()
        ]
    )
    print("dev cuts", cuts)
    x = np.concatenate(list(contrasts(load(parts / "fit"))))
    sequence = fit(x.reshape(-1, 6), np.tile([1, 0], len(x)))
    print("sequence", sequence)
    obj.update(library=dict(gate=gate, cuts=cuts.tolist(), sequence=sequence))
    sm.Model(obj)
    with dest.open("x") as f:
        json.dump(obj, f, allow_nan=False)


if __name__ == "__main__":
    train(*map(Path, sys.argv[1:]))
