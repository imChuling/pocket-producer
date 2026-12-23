"""R21. No held-out data used for fitting or parameter selection."""

import sys
import hashlib
from pathlib import Path
import json
import numpy as np
from scipy.optimize import minimize
from scipy.special import logsumexp, softmax
from train_harmonic import load, sections, hs, sm, instruments
from train_placement import displace
from ranking import melody_fit as mf


def examples(songs):
    out = []
    fold = {
        artist: i % 5 for i, artist in enumerate(sorted({v[0] for v in songs.values()}))
    }
    for key, (a, b, _) in sections(songs):
        x = mf.context(a)
        target = mf.center(hs.profile(b).channels[0])
        n = min(len(x), len(target))
        out.append((a, b, x[:n], target[:n], fold[songs[key][0]]))
    return out


def matrices(data):
    xx = np.zeros((5, mf.WIDTH, mf.WIDTH))
    xy = np.zeros((5, mf.WIDTH))
    for a, b, x, y, k in data:
        m = mf.design(x).reshape(-1, mf.WIDTH)
        xx[k] += m.T @ m
        xy[k] += m.T @ y.ravel()
    return xx, xy


def ridge(xx, xy, lam):
    return np.linalg.solve(xx + np.eye(len(xy)) * lam, xy)


def curves(rows, w, peers, head):
    designs = []
    rng = np.random.default_rng(21)
    for i, (a, b, x, target, k) in enumerate(rows):
        pred = mf.predict(x, w[k])
        lag = i % 9 - 4
        moved = displace(b, 0, lag)
        for other in (moved, peers[rng.integers(len(peers))][1]):
            right = hs.profile(other)
            if right is None:
                continue
            g = hs.grid(hs.profile(a), right)
            proposal = head.choose(g, a, other)
            if proposal is None:
                continue
            d = round(proposal[2] / hs.MS)
            raw = mf.pitch_features(x, pred, other, g, d)
            if other is moved:
                y = np.eye(12)[5]
            else:
                left = target[max(0, d) :]
                backing = mf.center(right.channels[0, max(-d, 0) :])
                stop = min(len(left), len(backing))
                y = softmax(8 * mf.contrast(left[:stop], backing[:stop]))
            designs.append((raw, y))
    return tuple(map(np.stack, zip(*designs)))


def train(parts, fs, old, dest):
    train, dev = [load(parts / key) for key in ("fit", "dev")]
    assert not {a for a, _ in train.values()} & {a for a, _ in dev.values()}
    xx, xy = map(np.array, matrices(data := examples(train)))
    valid = examples(dev)
    options = []
    for lam in (1, 10, 100, 1000):
        w = ridge(xx.sum(0), xy.sum(0), lam)
        align = np.mean(
            [np.mean((mf.predict(x, w) * y).sum(-1)) for _, _, x, y, _ in valid]
        )
        options.append((align, lam, w))
        print("backing dev", lam, align, flush=True)
    _, lam, w = max(options)
    # Artist-disjoint out-of-fold scores avoid training the shift estimator on memorized targets.
    cross = [ridge(xx.sum(0) - u, xy.sum(0) - v, lam) for u, v in zip(xx, xy)]
    prior = sm.load_model(old).library.harmonic
    x, y = curves(data, cross, list(instruments(fs, "train")), prior)
    a, b = curves(valid, [w] * 5, list(instruments(fs, "dev")), prior)
    choices = []
    for penalty in (0.00001, 0.0001, 0.001, 0.01):

        def loss(h):
            z = x @ h
            delta = softmax(z, axis=1) - y
            return (
                logsumexp(z, axis=1) - (z * y).sum(1)
            ).mean() + penalty * h @ h / 2, np.einsum("ij,ijk->k", delta, x) / len(
                x
            ) + penalty * h

        res = minimize(loss, np.zeros(mf.PITCH), jac=True, method="BFGS")
        assert res.success
        z = a @ res.x
        score = float((logsumexp(z, axis=1) - (z * b).sum(1)).mean())
        choices.append((score, penalty, res.x))
        print("pitch dev", penalty, score)
    _, penalty, h = min(choices)
    raw = json.loads(old.read_text())
    raw["library"]["harmonic"]["melody"] = dict(
        context=w.tolist(), pitch=h.tolist(), ridge=lam, penalty=penalty
    )
    sm.Model(raw)
    dest.write_text(json.dumps(raw, allow_nan=False))
    print("fit/dev", len(data), len(valid), len(y), len(b))
    print("frozen", hashlib.sha256(dest.read_bytes()).hexdigest())


if __name__ == "__main__":
    train(*map(Path, sys.argv[1:]))
