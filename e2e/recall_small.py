"""Post-freeze check of small requests with two or four candidates."""

import json
import sys
from pathlib import Path

from recall_eval import paired, read, sm


def run(folder, extra, old, new):
    models = [sm.load_model(p) for p in (old, new)]
    for label, path, split in [
        ("fresh", extra, "transfer"),
        ("history", folder, "test"),
    ]:
        data = read(path, extra, split)
        for size in [2, 4]:
            print(label + str(size), json.dumps(paired(data, models, size)), flush=True)


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
