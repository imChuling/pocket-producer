"""Learn conditional pitch and temporal evidence without test-set optimization."""

import json
import sys
from pathlib import Path
from dataclasses import replace

import numpy as np
from scipy.optimize import minimize
from scipy.special import logsumexp, softmax
from train_joint import crop, examples, load, hs
from train_preserve import annotated
from sketch_data import ROOT, NOTES
from ranking import intent_fit as model


def fit_softmax(x, y, v, t, penalties):
    scale = (x - x.mean(1, keepdims=True)).std((0, 1)).clip(min=0.01)
    scaled = x / scale
    options = []
    for penalty in penalties:

        def loss(w):
            z = scaled @ w
            obj = (logsumexp(z, axis=1) - (z * y).sum(1)).mean()
            grad = np.einsum("ij,ijk->k", softmax(z, axis=1) - y, scaled) / len(y)
            return obj + penalty * (w @ w) / 2, grad + penalty * w

        res = minimize(loss, np.zeros(x.shape[-1]), method="L-BFGS-B", jac=True)
        assert res.success
        w = res.x / scale
        z = v @ w
        options.append(((logsumexp(z, axis=1) - (z * t).sum(1)).mean(), penalty, w))
    score, penalty, w = min(options)
    print("fit/dev", len(y), len(v), "penalty", penalty, "dev NLL", score)
    return w


def key_data(fs, split, labels):
    x, y = [], []
    for row, c in annotated(fs, split):
        m = labels[row["id"]]
        x.append(model.key_features(hs.profile(c)))
        y.append(np.eye(24)[NOTES.index(m["key"]) + 12 * (m["mode"] == "min")])
    return np.stack(x), np.stack(y)


def shape(c, amount):
    t = np.arange(len(c.rms))
    pos = t + amount * np.sin(t * 2 * np.pi / len(t))

    def warp(x):
        return np.interp(pos, t, x)

    return replace(
        c,
        chroma=np.stack([warp(x) for x in c.chroma]),
        rms=warp(c.rms),
        onset=warp(c.onset),
    )


def pair(a, b, lag, style):
    n = min(len(a.rms), len(b.rms)) - 45
    if style == 1:
        # A solo entrance before the backing. Preserve later notes.
        mask = np.arange(len(b.rms)) >= 45
        b = replace(b, chroma=b.chroma * mask, rms=b.rms * mask, onset=b.onset * mask)
    if style == 2:
        a, b = shape(a, 5), shape(b, 5)
    return crop(a, max(0, -lag), n), crop(b, max(0, lag), n)


def clock_data(rows, dev):
    x, y, targets = [], [], []
    for i, (a, b, *_) in enumerate(rows):
        lags = (0, 0, 0, -36, 20, 29, -23, 39, -18) if dev else (0, (i * 19) % 81 - 40)
        for j, lag in enumerate(lags):
            style = (j if dev else i) % 3
            left, right = pair(a, b, lag, style)
            x.append(model.evidence(left, right, 0))
            y.append(softmax(-((model.TICKS - lag) ** 2) / 10))
            targets.append(lag)
    return np.array(x), np.array(y), np.array(targets)


def train(base, fs, old, out):
    raw = json.loads(old.read_text())
    labels = {
        m["freesound_id"]: m for m in map(json.loads, (ROOT / "manifest.jsonl").open())
    }
    key = fit_softmax(
        *key_data(fs, "train", labels),
        *key_data(fs, "dev", labels),
        (0.0005, 0.005, 0.02, 0.1, 0.3),
    )
    fit, dev = [load(base / k) for k in ("fit", "dev")]
    assert not {a for a, _ in fit.values()} & {a for a, _ in dev.values()}
    known = examples(dev)
    x, y, _ = clock_data(examples(fit), False)
    v, t, truth = clock_data(known, True)
    w = fit_softmax(x, y, v, t, (0.001, 0.005, 0.02, 0.1))
    scores = v @ w
    trials = []
    for cost in np.arange(0, 0.61, 0.02):
        offsets = np.array(
            [model.decide(z, cost)[1] / (512000 / 22050) for z in scores]
        )
        err = abs(offsets - truth)
        keep = (offsets[truth == 0] == 0).mean()
        hit = (err[truth != 0] <= 10).mean()
        wrong = ((err[truth != 0] > 10) & (offsets[truth != 0] != 0)).mean()
        utility = keep + hit - wrong * 0.35 - err.mean() * 0.006
        trials.append((utility, float(cost), keep, hit, wrong, err.mean()))
    print("temporal", trials[::5])
    best = max(trials)
    print("chosen clock", best)
    cfg = raw["library"]["harmonic"]["melody"]["preserve"]["joint"]
    cfg["intent"] = dict(time=w.tolist(), key=key.tolist(), cost=best[1])
    out.write_text(json.dumps(raw, allow_nan=False))


if __name__ == "__main__":
    train(*map(Path, sys.argv[1:]))
