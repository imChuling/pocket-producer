"""R23 train a joint shift and entry classifier on local MUSDB fit/dev artists."""

import hashlib
import json
import sys
from pathlib import Path
from dataclasses import replace
import numpy as np
from scipy.special import softmax, logsumexp
from scipy.optimize import minimize
from train_melody import load, examples, matrices, ridge, sm, hs, mf, displace
from ranking import joint_fit as jf


def fit_chords(data):
    xy = np.zeros((5, mf.WIDTH, 2))
    for _, b, x, _, fold in data:
        target = np.log(jf.observed(hs.profile(b))[: len(x)])
        target -= target.mean((1, 2), keepdims=True)
        xy[fold] += mf.design(x).reshape(-1, mf.WIDTH).T @ target.transpose(
            0, 2, 1
        ).reshape(-1, 2)
    return xy


def crop(c, start, n):
    sl = slice(start, start + n)
    return replace(
        c,
        chroma=c.chroma[:, sl],
        rms=c.rms[sl],
        onset=c.onset[sl],
        times=c.times[:n],
        duration=n * mf.HOP / 1000,
    )


def design(rows, contexts, chords, key, dev):
    xs = []
    targets = []
    for i, (a, b, x, _, fold) in enumerate(rows):
        for mode in range(3):
            lag = 0 if mode == 0 else (-4, 2, -1, 3, 4, -2, 1, -3)[(i + mode) % 8]
            if mode == 2:
                # No silence cue. Use overlapping excerpts of the two performances.
                n = min(len(a.rms), len(b.rms)) - 40
                left = crop(a, max(lag, 0) * 10, n)
                right = crop(b, max(-lag, 0) * 10, n)
            else:
                left, right = a, displace(b, 0, lag)
            u, v = hs.profile(left), hs.profile(right)
            if not u or not v:
                continue
            g = hs.grid(u, v)
            if g[5 - lag, 5, 10] < 0.32:
                continue
            features = mf.context(left)
            encoded = features, mf.predict(features, contexts[fold])
            xx = jf.features(left, right, v, g, encoded, chords[fold], key)
            xs.append(xx)
            # Every pitch rotation permutes the same grid. Index 5 is the native pitch.
            targets.append((5 - lag, mode))
    print("dev" if dev else "fit", len(rows), len(xs), flush=True)
    return np.stack(xs), np.array(targets)


def fit(data, dev):
    x, y = data
    v, t = dev
    # Learn the likelihood with a uniform shift prior, then calibrate abstention separately.
    scale = (x - x.mean((1, 2), keepdims=True)).std((0, 1, 2)).clip(min=0.05)
    x = (x - x[np.arange(len(y)), y[:, 0], 5][:, None, None, :]) / scale
    x = x.reshape(len(x), -1, jf.WIDTH)

    def loss(w):
        z = x @ w
        return (
            logsumexp(z, axis=1).mean() + lam * w @ w / 2,
            np.einsum("ij,ijk->k", softmax(z, axis=1), x) / len(z) + lam * w,
        )

    options = []
    for lam in (0.001, 0.005, 0.02, 0.1):
        res = minimize(loss, np.zeros(jf.WIDTH), jac=True, method="BFGS")
        assert res.success
        w = res.x / scale
        z = v @ w
        ce = (logsumexp(z, axis=(1, 2)) - z[np.arange(len(z)), t[:, 0], 5]).mean()
        options.append((ce, lam, w))
        print("dev", lam, ce)
    return min(options)[2]


def calibrate(dev, w):
    x, t = dev
    mass = softmax(np.where(x[:, :, :, 10] >= 0.32, x @ w, -np.inf), axis=(1, 2))
    prob = mass.sum(1)
    gain = prob.max(1, keepdims=True) - prob
    best = prob.argmax(1)
    options = []
    for cost in np.arange(0, 0.4, 0.0025):
        edits = gain > cost
        keep = 1 - edits[:, 5].mean()
        recover = ((edits.sum(1) - edits[:, 5]) * (best == 5)).mean() / 11
        if recover >= 0.95 * (best == 5).mean():
            options.append((keep + recover, cost, keep, recover))
    print("pitch frontier", options[::20])
    p = max(options)
    prob = mass.sum(2)
    options = []
    for cost in np.arange(0, 0.5, 0.0025):
        i = np.where(prob.max(1) - prob[:, 5] > cost, prob.argmax(1), 5)
        error = np.abs(i - t[:, 0])
        keep = np.mean(i[t[:, 1] == 0] == 5)
        correct = np.mean(error[t[:, 1] != 0] <= 1)
        # Reward actual correction, penalize large errors. Never reward keeping
        # an injected one-bin shift as a correct decision.
        fixed = np.mean(((error <= 1) & (i != 5))[t[:, 1] != 0])
        utility = 0.5 * keep + 0.5 * fixed - 0.1 * error.mean()
        options.append((utility, cost, keep, correct, fixed))
    print("time frontier", options[::20])
    time = max(o for o in options if o[4] >= 0.90 * options[0][4])
    print("pitch", p, "timing", time)
    return [float(p[1]), float(time[1])]


def train(parts, prior, dest):
    raw = json.loads(prior.read_text())
    cfg = raw["library"]["harmonic"]["melody"]
    a, b = [load(parts / k) for k in ("fit", "dev")]
    assert not {v[0] for v in a.values()} & {v[0] for v in b.values()}
    rows = examples(a)
    xx, xy = matrices(rows)
    targets = fit_chords(rows)
    c = ridge(xx.sum(0), targets.sum(0), cfg["ridge"])

    def oof(y):
        return [ridge(xx.sum(0) - u, y.sum(0) - v, cfg["ridge"]) for u, v in zip(xx, y)]

    key = np.asarray(cfg["preserve"]["key"])
    data = design(rows, oof(xy), oof(targets), key, False)
    dev = design(examples(b), [np.asarray(cfg["context"])] * 5, [c] * 5, key, True)
    w = fit(data, dev)
    costs = calibrate(dev, w)
    cfg["preserve"]["joint"] = dict(chords=c.tolist(), weights=w.tolist(), costs=costs)
    sm.Model(raw)
    dest.write_text(json.dumps(raw, allow_nan=False))
    print(hashlib.sha256(dest.read_bytes()).hexdigest())


if __name__ == "__main__":
    train(*map(Path, sys.argv[1:]))
