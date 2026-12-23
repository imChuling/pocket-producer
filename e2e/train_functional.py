"""Distill soft functional harmony. Calibrate expected time loss on continuous crops."""

from pathlib import Path
import json
import sys

import numpy as np
from scipy.special import softmax, logsumexp
from train_joint import examples, load, mf, hs, ridge, matrices, crop, jf
from ranking import functional as fn, phrase_fit as pf


def fit(base, source, out):
    raw = json.loads(source.read_text())
    cfg = raw["library"]["harmonic"]["melody"]
    joint = cfg["preserve"]["joint"]
    clock = pf.Clock(joint["phrase"])
    fit, dev = [load(base / k) for k in ("fit", "dev")]
    assert not {a for a, _ in fit.values()} & {a for a, _ in dev.values()}
    rows = examples(fit)
    xx, _ = matrices(rows)
    xy = np.zeros((mf.WIDTH, 7))
    for _, b, x, _, _ in rows:
        target = fn.observation(b, hs.profile(b))["posterior"][: len(x)]
        y = np.log(0.002 + target)
        y -= y.mean((1, 2), keepdims=True)
        xy += mf.design(x).reshape(-1, mf.WIDTH).T @ y.transpose(0, 2, 1).reshape(-1, 7)
    w = ridge(xx.sum(0), xy, cfg["ridge"])
    data = []
    for a, b, *_ in examples(dev):
        for lag in (0, 17, -21, 29, -35, 40, -39):
            n = min(len(a.rms), len(b.rms)) - 42
            left, right = crop(a, 0, n), crop(b, 0, n)
            if lag:
                left = crop(a, max(0, -lag), n)
                right = crop(b, max(0, lag), n)
            u, v = hs.profile(left), hs.profile(right)
            if not u or not v:
                continue
            g = hs.grid(u, v)
            x = mf.context(left)
            voice = x, mf.predict(x, np.array(cfg["context"]))
            design = jf.features(
                left,
                right,
                v,
                g,
                voice,
                np.array(joint["chords"]),
                np.array(cfg["preserve"]["key"]),
            )
            prior = np.where(
                g[:, :, 10] >= 0.32, design @ np.array(joint["weights"]), -np.inf
            )
            j = 5 + round(lag / 10)
            if not np.isfinite(prior[j, 5]):
                continue
            s = fn.similarity(x, v, fn.observation(right, v), w)
            local, z = pf.regional(clock, left, right)
            data.append((lag, prior, s, z, pf.action(local, clock.cost)))
    lag, prior, s, z, choices = zip(*data)
    y = np.array(lag)
    options = []
    for amount in (0, 0.25, 0.5, 1.0, 2.0, 4.0):
        for strength in (0, 5, 10, 20, 40):
            scores = (
                np.array(prior)
                + amount * np.array(s)
                + strength * np.array(z)[:, :, None]
            )
            loss = np.mean(
                logsumexp(scores, axis=(1, 2))
                - scores[np.arange(len(y)), 5 + np.rint(y / 10).astype(int), 5]
            )
            options.append((loss, amount, strength))
    print(
        "dev baseline, best, functional only",
        options[0],
        min(options),
        min(o for o in options if o[2] == 0 and o[1] > 0),
    )
    _, amount, strength = min(options)
    scores = np.array(prior) + amount * np.array(s) + strength * np.array(z)[:, :, None]
    p = softmax(scores, axis=(1, 2)).sum(2)
    trials = []
    for cost in np.arange(0, 0.46, 0.005):
        pred = (pf.policy(p, cost) - 5) * 10
        pred = np.array(
            [i if state == "abstain" else k for i, (state, k) in zip(pred, choices)]
        )
        keep = np.mean(pred[y == 0] == 0)
        hit = np.mean(abs(pred - y)[y != 0] <= 10)
        mae = np.mean(abs(pred - y)[y != 0])
        wrong = np.mean(((pred != 0) & (abs(pred - y) > 10))[y != 0])
        trials.append(
            (keep + hit - 0.008 * mae - 0.2 * wrong, float(cost), keep, hit, mae, wrong)
        )
    print("dev", len(y), trials[::10])
    chosen = max(t for t in trials if t[3] >= 0.70 * trials[0][3])
    print("chosen", chosen)
    pitch = softmax(scores, axis=(1, 2)).sum(1)
    # Equal weight per recording and equal cost for native vs transposed takes.
    trials = []
    for cost in np.arange(0, 0.41, 0.0025):
        move = pitch.max(1, keepdims=True) - pitch > cost
        exact = ((move.sum(1) - move[:, 5]) * (pitch.argmax(1) == 5)).mean() / 11
        keep = 1 - move[:, 5].mean()
        trials.append((keep + exact, float(cost), keep, exact))
    best = max(t for t in trials if t[3] >= 0.95 * trials[0][3])
    joint["costs"][0] = best[1]
    print("pitch", best)
    joint["functional"] = dict(
        weights=w.tolist(), mix=amount, strength=strength, cost=chosen[1]
    )
    out.write_text(json.dumps(raw, allow_nan=False))


if __name__ == "__main__":
    fit(*map(Path, sys.argv[1:]))
