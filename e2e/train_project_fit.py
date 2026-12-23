"""Train offline with disjoint songs and artists. Never reads personal metadata.

Each query holds out a part and ranks it alongside five other performances
of that role. Removing the true part tests rejection on the same distractors.
"""

import argparse
import json
import os
from pathlib import Path

import numpy as np
from scipy.optimize import minimize
from scipy.special import expit

from ranking import arrangement, part_match
from ranking.beat_sync import decode_frames
from ranking.project_fit import VERSION, edge, pool


def queries(folder):
    parts = part_match.load_network(os.environ["POCKET_PART_MATCH_WEIGHTS"])
    local = arrangement.load_model(os.environ["POCKET_ARRANGEMENT_WEIGHTS"])
    songs = [
        [decode_frames(t) for t in json.loads(p.read_text())]
        for p in sorted(folder.glob("*.json"))
    ]
    if len(songs) < 6:
        raise ValueError("Need six performances")
    rng = np.random.default_rng(291)
    rows = []
    for i, project in enumerate(songs):
        for role in range(4):
            others = [(role + j) % 4 for j in (1, 2, 3)]
            distractors = rng.choice(
                [j for j in range(len(songs)) if j != i], 5, replace=False
            )
            candidates = [i, *distractors]
            grid = [
                [edge(songs[j][role], project[k], parts, local) for k in others]
                for j in candidates
            ]
            if any(e is None for g in grid for e in g):
                continue
            rows.append((i, np.array(grid)))
    return rows


def matrix(rows, size):
    return np.array([[pool(e[:size]) for e in grid] for _, grid in rows])


def fit(x):
    # Contrast each correct completion against each of its distractors.
    d = (x[:, 0:1, :] - x[:, 1:, :]).reshape(-1, x.shape[-1])
    scale = np.maximum(x.std((0, 1)), 0.02)
    d = d / scale

    def loss(w):
        v = d @ w
        return np.logaddexp(0, -v).mean() + 0.03 * (w @ w), -d.T @ expit(-v) / len(
            d
        ) + 0.06 * w

    result = minimize(loss, np.zeros(x.shape[-1]), jac=True, method="L-BFGS-B")
    if not result.success:
        raise RuntimeError(result.message)
    return np.r_[result.x / scale, 0.0]


def scores(rows, size, weights):
    edges = np.array([x[:, :size, 0] for _, x in rows])
    return {
        "best_pair": edges.max(-1),
        "pair_mean": edges.mean(-1),
        "project": matrix(rows, size) @ weights[:-1] + weights[-1],
    }


def metrics(rows, weights, thresholds):
    report = {}
    for size in (2, 3):
        table = scores(rows, size, weights)
        case = {}
        for name, x in table.items():
            winner = x[:, 0] > x[:, 1:].max(1)
            if name == "best_pair":
                baseline = winner
            cut = thresholds[name]
            # Resample songs, retaining all missing-role queries of a sampled song.
            ids = np.asarray([i for i, _ in rows])
            change = winner.astype(int) - baseline.astype(int)
            grouped = np.array(
                [[change[ids == i].sum(), (ids == i).sum()] for i in np.unique(ids)]
            )
            rng = np.random.default_rng(90)
            sims = grouped[rng.integers(len(grouped), size=(5000, len(grouped)))].sum(1)
            case[name] = dict(
                queries=len(x),
                songs=len(grouped),
                top_one=int(winner.sum()),
                correct_accepted=int((winner & (x[:, 0] >= cut)).sum()),
                wrong_accepted=int((~winner & (x[:, 1:].max(1) >= cut)).sum()),
                false_when_missing=int((x[:, 1:].max(1) >= cut).sum()),
                paired_ci_vs_best=np.quantile(sims[:, 0] / sims[:, 1], [0.025, 0.975])
                .round(4)
                .tolist(),
            )
        report[size] = case
    return report


def run(root, output, action):
    if action == "fit":
        rows = queries(root / "fit")
        dev = queries(root / "dev")
        weights = fit(np.concatenate([matrix(rows, n) for n in (2, 3)]))
        development = [scores(dev, n, weights) for n in (2, 3)]
        # Calibrate once for both sizes, using only missing-part queries.
        cut = {
            key: float(
                np.quantile(
                    np.concatenate([d[key][:, 1:].max(1) for d in development]), 0.95
                )
            )
            for key in development[0]
        }
        artifact = dict(
            version=VERSION,
            coefficients=weights.tolist(),
            threshold=cut["project"],
            thresholds=cut,
            fit_queries=len(rows),
            development_queries=len(dev),
        )
        output.write_text(json.dumps(artifact, indent=2))
        return metrics(dev, weights, cut)
    artifact = json.loads(output.read_text())
    return metrics(
        queries(root / action),
        np.array(artifact["coefficients"]),
        artifact["thresholds"],
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("fit", "test", "transfer"))
    parser.add_argument("root", type=Path)
    parser.add_argument("model", type=Path)
    args = parser.parse_args()
    print(json.dumps(run(args.root, args.model, args.action), indent=2))
