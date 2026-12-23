"""Fit cross-recording ranking from hidden native backing. Keep edit decisions frozen."""

from pathlib import Path
import sys
import hashlib
import json

import numpy as np
from train_joint import hs, mf, jf, examples, matrices, ridge, fit_chords, load, sm
from train_melody import instruments


def sample(rows, contexts, chords, parts, head, count):
    groups = []
    rng = np.random.default_rng(2304)
    joint = head.melody.guard.joint
    for a, b, x, _, k in rows:
        pred = mf.predict(x, contexts[k])
        left, reference = hs.profile(a), hs.profile(b)
        group = []
        for ix in rng.choice(len(parts), min(count, len(parts)), replace=False):
            _, other, right = parts[ix]
            grid = hs.grid(left, right)
            mask = grid[:, :, 10] >= 0.32
            if not mask.any():
                continue
            z = jf.features(
                a, other, right, grid, (x, pred), chords[k], head.melody.guard.key
            )
            logits = np.where(mask, z @ joint.weights, -np.inf)
            i, j = jf.decide(logits, *joint.costs)
            if not mask[i, j]:
                i = logits[:, j].argmax()
            # Never use reference features for the user-facing decision.
            # Compare short-time centered chroma, independent of chosen pair labels.
            d = i - 5
            u = mf.center(reference.channels[0, max(d, 0) :])
            v = mf.center(right.channels[0, max(-d, 0) :])
            n = min(len(u), len(v))
            target = mf.contrast(u[:n], v[:n])[j]
            base = grid[i, j] @ head.w + 2 * z[i, j, 25]
            group.append((z[i, j], target, base))
        if len(group) >= 2:
            groups.append(tuple(map(np.stack, zip(*group))))
    print("groups, pairs", len(groups), sum(len(g[0]) for g in groups), flush=True)
    return groups


def train(parts, fs, prior, dest):
    raw = json.loads(prior.read_text())
    head = sm.Model(raw).library.harmonic
    cfg = raw["library"]["harmonic"]["melody"]
    a, b = [load(parts / k) for k in ("fit", "dev")]
    assert not {v[0] for v in a.values()} & {v[0] for v in b.values()}
    rows = examples(a)
    xx, xy = matrices(rows)

    def oof(y):
        return [ridge(xx.sum(0) - u, y.sum(0) - v, cfg["ridge"]) for u, v in zip(xx, y)]

    data = sample(
        rows, oof(xy), oof(fit_chords(rows)), list(instruments(fs, "train")), head, 6
    )
    valid = sample(
        examples(b),
        [head.melody.context] * 5,
        [head.melody.guard.joint.chords] * 5,
        list(instruments(fs, "dev")),
        head,
        64,
    )
    x = np.concatenate([u - u.mean(0) for u, _, _ in data])
    y = np.concatenate([v - v.mean() for _, v, _ in data])
    options = []

    def center(x):
        return (x - x.mean()) / max(x.std(), 1e-6)

    for lam in (1.0, 10.0, 100.0):
        w = ridge(x.T @ x, x.T @ y, lam)
        for mix in (0.0, 0.5, 1.0):
            quality = []
            for u, v, base in valid:
                logits = (1 - mix) * center(base) + mix * center(u @ w)
                quality.append(
                    (v[logits.argmax()], center(v) @ center(logits) / len(v))
                )
            top, corr = np.mean(quality, 0)
            print(lam, mix, top, corr, flush=True)
            options.append((top + 0.1 * corr, -mix, lam, w))
    _, negative, penalty, w = max(options, key=lambda z: z[0])
    cfg["preserve"]["joint"].update(ranking=w.tolist(), mix=-negative)
    print("rank mix", -negative, "ridge", penalty)
    sm.Model(raw)
    dest.write_text(json.dumps(raw, allow_nan=False))
    print(hashlib.sha256(dest.read_bytes()).hexdigest())


if __name__ == "__main__":
    train(*map(Path, sys.argv[1:]))
