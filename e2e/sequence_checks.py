"""Post-fit diagnostic on held-out synchronous and adjacent backing excerpts."""

import sys
from pathlib import Path
import json
import numpy as np
from train_library import load, sm, contrasts


def run(parts, weights):
    data = load(parts / "test")
    assert not {a for a, _ in data.values()} & {
        a for a, _ in load(parts / "fit").values()
    }
    w = sm.load_model(weights).library.sequence[:-1]
    delta = np.array([(rows[:, 0] - rows[:, 1]).mean(0) for rows in contrasts(data)])

    def wins(columns):
        return int(((delta[:, columns] @ w[columns]) > 0).sum())

    print(
        json.dumps(
            dict(
                songs=len(delta),
                all=wins([0, 1, 2, 3, 4, 5]),
                pitch_changes_only=wins([0, 1, 3]),
                rests_and_attacks_only=wins([2, 4, 5]),
                without_contour=wins([0, 2, 3, 4, 5]),
                without_breaks=wins([0, 1, 3, 4, 5]),
            )
        )
    )


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
