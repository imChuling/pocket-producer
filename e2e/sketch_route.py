"""Optional drum routing. Fit only on train, choose one threshold on dev."""

import json
import sys
from pathlib import Path

import numpy as np
from train_sketch import sm, usable, rows, fit
from sketch_data import ROOT


def train(folder, frozen, dest):
    vectors = {
        int(r["item_id"][5:]): r["embedding"]
        for r in map(json.loads, (ROOT / "items_msclap_packonly.jsonl").open())
    }

    def xy(split):
        docs = usable(rows(folder, split))
        x = np.array([vectors[d["id"]] for d in docs])
        return x / np.linalg.norm(x, axis=1, keepdims=True), np.array(
            [d["kind"] == "drums" for d in docs], dtype=float
        )

    orig = json.loads(frozen.read_text())
    w = np.array(fit(*xy("train"))[:-1])
    w /= np.linalg.norm(w)
    x, y = xy("dev")
    z = x @ w
    choices = []
    for t in z:
        predicted = z >= t
        if predicted.sum() >= 10 and y[predicted].mean() >= 0.95:
            choices.append((int(y[predicted].sum()), float(t), int(predicted.sum())))
    good, cutoff, total = max(choices)
    print(
        "dev correct, offers, total percussion",
        good,
        total,
        int(y.sum()),
        "cutoff",
        cutoff,
    )
    orig.update(drum_axis=w.tolist(), drum_cutoff=cutoff)
    sm.Model(orig)
    with dest.open("x") as f:
        json.dump(orig, f, allow_nan=False)


if __name__ == "__main__":
    train(*map(Path, sys.argv[1:]))
