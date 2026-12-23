"""Offline development experiment. Input: one anonymous frame-pair file per train song."""

import json
import sys
from pathlib import Path

import numpy as np
from scipy.optimize import minimize
from scipy.special import expit

from ranking.arrangement import VERSION, design
from ranking.beat_sync import decode_frames


def pairs(files):
    tracks = []
    for f in files:
        rows = json.loads(f.read_text())
        if rows:
            tracks.append([tuple(map(decode_frames, pair)) for pair in rows])
    for i, track in enumerate(tracks):
        for j, (voice, bed) in enumerate(track):
            other = tracks[(i + 1) % len(tracks)]
            for label, b in [
                ("together", bed),
                ("different", other[j % len(other)][1]),
            ]:
                x = design(voice, b)
                if x is not None:
                    yield i, j, label, x
            if len(track) > 1:
                x = design(voice, track[(j + 1) % len(track)][1])
                if x is not None:
                    yield i, j, "displaced", x


def fit(rows):
    x = np.stack([r[3] for r in rows])
    mu = x.mean(0)
    scale = np.maximum(x.std(0), 1e-5)
    y = np.array([r[2] == "together" for r in rows], float)
    sample = np.where(y, 0.5 / y.mean(), 0.5 / (1 - y.mean()))
    z = np.column_stack(((x - mu) / scale, np.ones(len(x))))

    def objective(w):
        score = z @ w
        penalty = 3 * np.r_[w[:-1], 0]
        loss = sample @ (np.logaddexp(score, 0) - y * score) + w @ penalty / 2
        return loss, z.T @ (sample * (expit(score) - y)) + penalty

    result = minimize(objective, np.zeros(z.shape[1]), jac=True, method="L-BFGS-B")
    if not result.success:
        raise RuntimeError(result.message)
    w = result.x[:-1] / scale
    return np.r_[w, result.x[-1] - w @ mu]


def evaluate(rows, w):
    scores = {(i, j, label): float(np.r_[x, 1] @ w) for i, j, label, x in rows}
    output = {}
    for label in ("together", "different", "displaced"):
        values = [score for (_, _, k), score in scores.items() if k == label]
        output[label] = {
            "count": len(values),
            "support_ge_one": sum(x >= 1 for x in values),
        }
        if label != "together":
            wins = [
                scores[i, j, "together"] > s
                for (i, j, k), s in scores.items()
                if k == label and (i, j, "together") in scores
            ]
            output[label].update(aligned_wins=sum(wins), comparisons=len(wins))
    return output


if __name__ == "__main__":
    folder, dest = map(Path, sys.argv[1:])
    songs = sorted(folder.glob("*.json"))
    assert len(songs) == 100
    train, heldout = songs[:75], songs[75:]
    assert not set(train) & set(heldout)
    examples = list(pairs(train))
    w = fit(examples)
    dest.write_text(
        json.dumps(dict(version=VERSION, coefficients=w.tolist()), indent=2)
    )
    print(
        json.dumps(
            dict(
                train_songs=len(train),
                train_examples=len(examples),
                heldout_songs=len(heldout),
                heldout=evaluate(list(pairs(heldout)), w),
            ),
            indent=2,
        )
    )
