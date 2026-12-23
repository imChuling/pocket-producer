"""Post-freeze checks of production inference under permuted candidate order."""

import json
import sys
from pathlib import Path

import numpy as np
from train_part_match import Network, load, resolve_artifact, load_weights
from ranking.cross_role import find_fits
from ranking.part_match import describe, feature_grid
from tools.part_evidence import _frames


def run(folder, checkpoint):
    songs = load(folder)
    rng = np.random.default_rng(15)
    ids = rng.permutation(np.arange(2 * len(songs)))

    def docs(t):
        return [
            dict(d, _id=str(ids[i * 2 + k]))
            for i, (_, pairs) in enumerate(songs.values())
            for k, d in enumerate(pairs[0][t])
        ]

    model = Network(json.loads(checkpoint.read_text()))
    weights = load_weights(resolve_artifact("artifacts/fusion-deploy/weights.json"))[
        "weights"
    ]
    source = docs(0)
    for t in (0, 1):
        candidates = docs(t)
        batch = model.score(
            feature_grid(
                [describe(_frames(x)) for x in source],
                [describe(_frames(x)) for x in candidates],
            )
        )
        results = []
        for i, q in enumerate(source):
            rng.shuffle(candidates)
            rows = find_fits(q, candidates, weights, network=model)
            for row in rows:
                j = int(np.where(ids == int(row["id"]))[0][0])
                assert abs(row["part_match"] - batch[i, j]) < 0.001 and i != j
            results.append([int(row["id"]) for row in rows])

        def hits(order):
            return sum(
                ids[j * 2 + (1 - i % 2)] in choices
                for i, choices in enumerate(results)
                for j in [order[i // 2]]
            )

        null = [hits(rng.permutation(len(songs))) for _ in range(1000)]
        print(
            t,
            "shuffled IDs, serving top3",
            hits(range(len(songs))),
            "randomized partners mean",
            np.mean(null),
            flush=True,
        )


if __name__ == "__main__":
    run(Path(sys.argv[1]), Path(sys.argv[2]))
