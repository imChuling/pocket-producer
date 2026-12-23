"""Post-hoc diagnostic. Fixed unison/synchrony means, same roles and pool."""
import json
import sys
from pathlib import Path

from train_part_match import evaluate, load


class Untrained:
    def score(self, values):
        # One unison channel per time scale and all six envelope statistics.
        return values[..., [0, 7, 14, 21, 22, 23, 24, 25, 26]].mean(axis=-1)


if __name__ == "__main__":
    results = evaluate(load(Path(sys.argv[1])), Untrained())
    print(json.dumps({k: v["learned"] for k, v in results.items()}))
