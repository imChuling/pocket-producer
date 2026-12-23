"""Fit placement separately from cross-recording selection."""

from dataclasses import replace
from train_harmonic import hs, sections, load, minimize, logsumexp, sm
from pathlib import Path
import sys
import json
import hashlib
import numpy as np


def displace(b, pitch, lag):
    def translate(x):
        padded = np.pad(x, [(0, 0)] * (x.ndim - 1) + [(50, 50)])
        start = 50 - lag * hs.STEP
        return padded[..., start : start + x.shape[-1]]

    return replace(
        b,
        chroma=translate(np.roll(b.chroma, pitch, axis=0)),
        onset=translate(b.onset),
        rms=translate(b.rms),
    )


def design(parts):
    data = []
    for i, (_, (a, b, _)) in enumerate(sections(load(parts))):
        pitch = (i * 5) % 11 - 5
        lag = (i * 3) % 9 - 4
        changed = displace(b, pitch, lag)
        left, right = hs.profile(a), hs.profile(changed)
        if not right:
            continue
        raw = hs.placement_grid(hs.grid(left, right), a, changed)
        data.append((raw - raw[5 - lag, 5 - pitch]).reshape(-1, hs.N + 2))
    return np.stack(data)


def train(parts, prior, out):
    x, dev = map(design, (parts / "fit", parts / "dev"))
    options = []
    for penalty in (0.00001, 0.0001, 0.001):

        def loss(w):
            z = x @ w
            norm = logsumexp(z, axis=1)
            grad = np.einsum("ij,ijk->k", np.exp(z - norm[:, None]), x) / len(x)
            return norm.mean() + penalty * (w @ w) / 2, grad + penalty * w

        res = minimize(loss, np.zeros(x.shape[2]), jac=True, method="L-BFGS-B")
        assert res.success
        score = logsumexp(dev @ res.x, axis=1).mean()
        print(len(x), len(dev), penalty, score)
        options.append((score, penalty, res.x))
    _, penalty, w = min(options)
    raw = json.loads(prior.read_text())
    raw["library"]["harmonic"].update(placement=w.tolist(), placement_penalty=penalty)
    sm.Model(raw)
    out.write_text(json.dumps(raw, allow_nan=False))
    print("frozen", hashlib.sha256(out.read_bytes()).hexdigest())


if __name__ == "__main__":
    train(*map(Path, sys.argv[1:]))
