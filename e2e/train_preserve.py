"""Fit the optional R22 layer from local fit/dev partitions only."""

from dataclasses import replace
import hashlib
import json
import sys
from pathlib import Path
import numpy as np
from scipy.optimize import minimize
from scipy.special import softmax, logsumexp, expit
from train_melody import load, sm, mf, hs, examples, matrices, ridge, displace
from train_sketch import rows, allowed, decode_frames
from ranking import preserve as p


def fit(x, y, penalty):
    def loss(w):
        z = x @ w
        if z.ndim == 1:
            return (np.logaddexp(0, z) - y * z).mean() + penalty * w @ w / 2, x.T @ (
                expit(z) - y
            ) / len(x) + penalty * w
        return (
            logsumexp(z, axis=1) - (z * y).sum(1)
        ).mean() + penalty * w @ w / 2, np.einsum(
            "ij,ijk->k", softmax(z, axis=1) - y, x
        ) / len(x) + penalty * w

    res = minimize(loss, np.zeros(x.shape[-1]), jac=True, method="BFGS")
    assert res.success
    return res.x


def annotated(fs, split):
    for d in rows(fs, split):
        if d["key"] is None or d["kind"] == "drums":
            continue
        c = decode_frames(d["record"])
        if hs.profile(c):
            yield d, c


def design(data, clips, weights, head, key, extended):
    pitch = []
    time = []

    def sample(a, b, voice, label, native=False):
        x, y = hs.profile(a), hs.profile(b)
        if not y:
            return
        grid = hs.grid(x, y)
        trial = head.choose(grid, a, b)
        if trial is None:
            return
        prior = trial[2]
        raw = mf.pitch_features(*voice, b, grid, round(prior / hs.MS))
        scores = raw @ head.melody.pitch
        if label is not None:
            pitch.append(
                (
                    p.tonal(voice[0], b, raw, scores, key),
                    np.eye(12)[(label + 5) % 12],
                    native,
                )
            )
        return prior, int(hs.SHIFTS[scores.argmax()])

    for i, (a, b, x, _, k) in enumerate(data):
        voice = (x, mf.predict(x, weights[k]))
        variants = [0, (-4, -3, -2, -1, 1, 2, 3, 4)[i % 8]]
        if extended:
            variants.append(None)
        for lag in variants:
            if lag is None:
                t = np.arange(len(b.rms)) * mf.HOP
                movement = np.array(
                    [0, 90, 180, 270, 360, 450]
                    if i % 2
                    else [0, 110, 220, 160, 60, -40]
                ) * (-1) ** (i // 2)

                def warp(y):
                    return np.interp(
                        t + np.interp(t, np.arange(6) * 2000, movement),
                        t,
                        y,
                        left=0,
                        right=0,
                    )

                c = replace(
                    b,
                    onset=warp(b.onset),
                    rms=warp(b.rms),
                    chroma=np.stack([warp(y) for y in b.chroma]),
                )
                target = movement[1:5]
            else:
                c = displace(b, 0, lag)
                target = np.full(4, -lag * hs.MS)
            choice = sample(a, c, voice, None if lag is None else 0, True)
            if choice:
                prior, steps = choice
                cues, offset, curve = p.timing(
                    a, c, steps, prior, head.melody.threshold, extended
                )
                err = np.mean(abs(offset + np.array(curve[:4]) - target))
                if offset or any(curve):
                    time.append(
                        (
                            cues,
                            np.mean(abs(target)) - err,
                            2 if lag is None else int(lag == 0),
                        )
                    )
    for a, left in clips:
        if a["kind"] not in ("vocal", "melody"):
            continue
        voice = head.melody.encode(left)
        for b, right in clips:
            if b["kind"] in ("guitar", "piano") and allowed(a, b):
                sample(left, right, voice, a["key"] - b["key"])
    print(
        "native/cross/timing",
        sum(i[2] for i in pitch),
        sum(not i[2] for i in pitch),
        len(time),
        flush=True,
    )
    return [np.stack(z) for z in zip(*pitch)], [np.stack(z) for z in zip(*time)]


def calibrate(train, dev, extended):
    x, y, _ = train[0]
    u, v, native = dev[0]
    options = []
    for lam in (0.001, 0.01, 0.1):
        w = fit(x, y, lam)
        z = u @ w
        loss = logsumexp(z, axis=1) - (z * v).sum(1)
        options.append((loss[native].mean() + loss[~native].mean(), lam, w))
    _, lam, pitch = min(options)
    # Marginalize every possible injected error so zero and nonzero each get half the mass.
    if extended:
        # Anchor the tonal estimate to the native vocal model in log space.
        pitch = 0.25 * pitch + 0.75 * np.array([1.0, 0, 0, 0, 0])
    prob = softmax(u @ pitch, axis=1)
    utility = prob + 0.4 * (np.roll(prob, 5, axis=1) + np.roll(prob, -5, axis=1))
    best = utility.argmax(1)
    correct = best == v.argmax(1)
    gains = utility.max(1, keepdims=True) - utility
    options = []
    for cost in np.arange(0, 0.501, 0.005):
        moved = gains > cost
        kept = 1 - (moved * v).sum(1)
        fixed = correct * (moved * (1 - v)).sum(1) / 11

        def balanced(z):
            return (z[native].mean() + z[~native].mean()) / 2

        recall = balanced(fixed) / max(balanced(correct), 0.001)
        if extended:
            recall = fixed[native].mean() / max(0.001, correct[native].mean())
        if recall >= (0.9 if extended else 0.8):
            options.append(
                (balanced(kept + fixed), float(cost), balanced(kept), recall)
            )
    print("pitch", lam, pitch, "dev utility/cost/keep/relative recovery", max(options))
    cost = max(options)[1]
    x, y, _ = train[1]
    u, v, steady = dev[1]
    timing = fit(x, (y > 0).astype(float), 0.005)
    choices = []
    for t in np.arange(-3, 3.01, 0.05):
        moved = u @ timing > t
        gain = np.mean([(moved * v)[steady == k].mean() for k in np.unique(steady)])
        choices.append((gain, -abs(t), float(t)))
    print("time", timing, "dev gain/threshold", max(choices))
    return dict(
        cost=cost,
        pitch=pitch.tolist(),
        timing=timing.tolist(),
        threshold=max(choices)[2],
    )


def train(parts, fs, old, dest, extended=True):
    head = sm.load_model(old).library.harmonic
    raw = json.loads(old.read_text())
    cfg = raw["library"]["harmonic"]["melody"]
    a, b = [load(parts / s) for s in ("fit", "dev")]
    assert not {v[0] for v in a.values()} & {v[0] for v in b.values()}
    train = examples(a)
    xx, xy = matrices(train)
    weights = [
        ridge(xx.sum(0) - u, xy.sum(0) - v, cfg["ridge"]) for u, v in zip(xx, xy)
    ]
    clips = list(annotated(fs, "train"))
    key = fit(
        np.stack([p.key_design(hs.profile(c).channels[0]) for _, c in clips]),
        np.stack([np.eye(12)[d["key"]] for d, _ in clips]),
        0.01,
    )
    print("key", len(clips), key, flush=True)
    fit_data = design(train, clips, weights, head, key, extended)
    valid = design(
        examples(b),
        list(annotated(fs, "dev")),
        [head.melody.context] * 5,
        head,
        key,
        extended,
    )
    cfg["preserve"] = dict(
        **(dict(revision=2) if extended else {}),
        key=key.tolist(),
        **calibrate(fit_data, valid, extended),
    )
    sm.Model(raw)
    dest.write_text(json.dumps(raw, allow_nan=False))
    print(hashlib.sha256(dest.read_bytes()).hexdigest())


if __name__ == "__main__":
    train(*map(Path, sys.argv[1:5]), extended="--pilot" not in sys.argv)
