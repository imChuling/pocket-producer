"""Fit a conditional log-linear model on locally cached musical frames."""

import hashlib
import json
import sys
from pathlib import Path
import numpy as np
from scipy.optimize import minimize
from scipy.special import logsumexp
from train_context import load, _frames, sm
from train_sketch import rows
from ranking import harmonic_search as hs
from ranking.beat_sync import decode_frames


def instruments(fs, split):
    for d in rows(fs, split):
        if d["kind"] in ("guitar", "piano"):
            clip = decode_frames(d["record"])
            view = hs.profile(clip)
            if view is not None:
                yield d["kind"], clip, view


def sections(songs):
    for key, (_, pairs) in songs.items():
        for pair in pairs:
            for i in range(2):
                clips = [_frames(d) for d in (*pair[i], pair[1 - i][1])]
                if all(hs.profile(c) is not None for c in clips):
                    yield key, clips


def design(songs, parts):
    rng = np.random.default_rng(2001)
    native = []
    transfer = []
    for _, clips in sections(songs):
        voice, back, next_part = map(hs.profile, clips)
        g = hs.grid(voice, back)
        reverse = hs.profile(
            type(clips[1])(
                clips[1].chroma[:, ::-1],
                clips[1].onset[::-1],
                clips[1].rms[::-1],
                clips[1].times,
                clips[1].duration,
            )
        )
        # Compete against wrong transpositions, phrase entry times, an adjacent
        # passage and the same pitch histogram with reversed chord order.
        native.append(
            np.stack(
                [
                    g[hs.ZERO],
                    *g[5, :5],
                    *g[5, 6:],
                    *g[:4, 5],
                    *g[7:, 5],
                    hs.grid(voice, next_part)[hs.ZERO],
                    hs.grid(voice, reverse)[hs.ZERO],
                ]
            )
        )
        # Teacher sees the ORIGINAL backing, never passed to the student.
        trials = []
        for k in rng.choice(len(parts), 6, replace=False):
            other = parts[k][2]
            ref = hs.grid(back, other)
            target = ref[:, :, 0] + 0.35 * ref[:, :, 1]
            trial = hs.grid(voice, other)
            trials.append((target[hs.ZERO], trial[hs.ZERO]))
            # Include other plausible transpositions of the very same recording.
            i, j = np.unravel_index(target.argmax(), target.shape)
            trials.append((target[i, j], trial[i, j]))
        trials.sort(key=lambda t: -t[0])
        transfer.append(np.stack([v for _, v in trials]))
    return np.stack(native), np.stack(transfer)


def train(parts, fs, prior, dest):
    train, dev = [load(parts / name) for name in ("fit", "dev")]
    assert not {x[0] for x in train.values()} & {x[0] for x in dev.values()}

    def sample(songs, split):
        peers = list(instruments(fs, split))
        x = design(songs, peers)
        print(split, len(songs), len(peers), [a.shape for a in x], flush=True)
        return x

    x = sample(train, "train")
    valid = sample(dev, "dev")

    def loss(data, w):
        total = 0
        grad = np.zeros_like(w)
        for a in data:
            logits = a @ w
            norm = logsumexp(logits, axis=1)
            total += (norm - logits[:, 0]).mean()
            prob = np.exp(logits - norm[:, None])
            grad += ((a * prob[:, :, None]).sum(1) - a[:, 0]).mean(0)
        return total, grad

    options = []
    for lam in (1e-5, 1e-4, 1e-3):

        def objective(w):
            value, grad = loss(x, w)
            return value + lam * w @ w / 2, grad + lam * w

        res = minimize(objective, np.zeros(hs.N), jac=True, method="L-BFGS-B")
        assert res.success
        score = loss(valid, res.x)[0]
        print("dev", lam, score)
        options.append((score, lam, res.x))
    _, penalty, w = min(options)
    raw = json.loads(prior.read_text())
    raw["library"]["harmonic"] = dict(weights=w.tolist(), penalty=penalty)
    sm.Model(raw)
    dest.write_text(json.dumps(raw, allow_nan=False))
    print("frozen", hashlib.sha256(dest.read_bytes()).hexdigest())


if __name__ == "__main__":
    train(*map(Path, sys.argv[1:]))
