"""Direct proxy task: predict a backing's pitch-class energy using voice only."""

import json
from pathlib import Path
import sys
import numpy as np
from train_melody import mf, hs, sm, load, sections
from train_context import _frames
from harmonic_eval import summary


def evaluation(head, pairs):
    per_song = []
    for a, b in pairs:
        view = hs.profile(b)
        encoded = head.melody.encode(a)
        if view is None or encoded is None:
            continue
        x, y = encoded
        n = min(len(y), len(view.sound))
        valid = view.sound[:n]
        truth = mf.center(view.channels[0, :n])[valid]
        simple = mf.center(x[:n, :, 0])[valid]
        out = y[:n][valid]
        static = mf.center(y[:n].mean(0, keepdims=True))
        observed = np.mean(np.sum(truth * out, axis=1))

        def score(q):
            return np.mean(np.sum(truth * q, axis=1))

        per_song.append([score(simple), score(static), score(out[::-1]), observed])
    values = np.array(per_song)
    return dict(
        n=len(values),
        means=values.mean(0).round(4).tolist(),
        vs_voice=summary(values[:, 3] - values[:, 0]),
        vs_static=summary(values[:, 3] - values[:, 1]),
        vs_reversed=summary(values[:, 3] - values[:, 2]),
    )


def run(parts, new, model):
    head = sm.load_model(model).library.harmonic
    pairs = {}
    for k, c in sections(load(parts / "test")):
        pairs.setdefault(k, c[:2])
    fresh = [
        list(map(_frames, json.loads(f.read_text())))
        for f in sorted(new.glob("*.json"))
    ]
    for key, data in (
        ("first", pairs.values()),
        ("fresh", [x[:2] for x in fresh]),
        ("hum", [(h, b) for _, b, h in fresh]),
    ):
        print(key, json.dumps(evaluation(head, data)))


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
