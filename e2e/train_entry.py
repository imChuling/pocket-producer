"""Estimate fixed offsets from musical evidence in a common interior."""

from pathlib import Path
from dataclasses import replace
import json
import sys
import hashlib
import numpy as np
from scipy.optimize import minimize
from scipy.special import softmax, logsumexp
from train_joint import load, sm, hs, mf, crop
from train_melody import sections
from ranking import entry_fit as ef


def design(songs, head=None):
    data = []
    rng = np.random.default_rng(2301)
    for _, (a, b, _) in sections(songs):
        lag = rng.integers(13, 43) * rng.choice([-1, 1])
        t = np.arange(len(b.rms))
        for kind in range(5):
            left = a
            target = 0 if kind in (0, 3, 4) else -lag
            if kind == 2:
                n = min(len(a.rms), len(b.rms)) - 45
                left = crop(a, max(lag, 0), n)
                c = crop(b, max(-lag, 0), n)
            else:
                movement = np.array(
                    [
                        [0] * 6,
                        [0] * 6,
                        [0] * 6,
                        [0, 4, 9, 13, 17, 21],
                        [0, 5, 9, 6, 1, -4],
                    ][kind]
                ) * np.sign(lag)
                offset = np.interp(t * mf.HOP, np.arange(6) * 2000, movement)

                def warp(x):
                    return np.interp(t + offset + target, t, x, left=0, right=0)

                c = replace(
                    b,
                    onset=warp(b.onset),
                    rms=warp(b.rms),
                    chroma=np.stack([warp(y) for y in b.chroma]),
                )
            if not hs.profile(left) or not hs.profile(c):
                continue
            if head:
                from preserve_eval import render

                trial = render(head, left, c)
                if trial is None:
                    continue
                prior = trial[2]
                data.append(
                    (
                        head.melody.guard.joint.entry.support(left, c, prior),
                        round(prior / mf.HOP),
                        target,
                        kind,
                    )
                )
            else:
                data.append((ef.evidence(left, c), target, kind))
    print("samples", len(data), flush=True)
    return tuple(map(np.stack, zip(*data)))


def run(parts, old, new):
    a, b = [load(parts / s) for s in ("fit", "dev")]
    assert not {x[0] for x in a.values()} & {x[0] for x in b.values()}
    x, t, g = design(a)
    v, r, k = design(b)
    # Reweight so steady, moving and displaced examples have equal group mass.
    weight = np.choose(g, [1.0, 0.5, 0.5, 0.5, 0.5])
    weight /= weight.sum()
    label = softmax(-0.5 * ((ef.TICKS - t[:, None]) / 1.6) ** 2, axis=1)
    choices = []
    for lam in (0.00001, 0.0001, 0.001, 0.01):

        def loss(w):
            z = x @ w
            return (
                (logsumexp(z, axis=1) - (z * label).sum(1)) @ weight + lam * w @ w / 2,
                np.einsum("ij,ijk,i->k", softmax(z, axis=1) - label, x, weight)
                + lam * w,
            )

        res = minimize(loss, np.zeros(ef.WIDTH), jac=True, method="BFGS")
        assert res.success
        lag, gain = ef.delta(v @ res.x)
        for cost in np.r_[0, np.unique(gain)]:
            y = np.where((gain > cost) & (abs(lag) > 2), lag, 0)
            err = abs(y - r)
            keep = np.mean(y[k == 0] == 0)
            drift = np.mean(err[k >= 3])
            fixed = np.mean(err[(k == 1) | (k == 2)] <= 10)
            dist = np.mean(err[(k == 1) | (k == 2)])
            utility = 0.5 * (keep + fixed) - 0.01 * (dist + drift)
            choices.append((utility, keep, fixed, dist, drift, cost, lam, res.x))
    best = max(z[2] for z in choices)
    result = max(
        (z for z in choices if z[1] >= 0.70 and z[4] <= 8.5),
        key=lambda z: z[2] - 0.008 * z[3] + 0.15 * z[1] - 0.005 * z[4],
    )
    print("dev utility/keep/correct/mae/drift/cost/lambda", result[:-1], best)
    raw = json.loads(old.read_text())
    obj = raw["library"]["harmonic"]["melody"]["preserve"]["joint"]
    obj["entry"] = dict(weights=result[-1].tolist(), cost=result[5])
    sm.Model(raw)
    new.write_text(json.dumps(raw, allow_nan=False))
    print(hashlib.sha256(new.read_bytes()).hexdigest())


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
