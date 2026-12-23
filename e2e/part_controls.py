"""Descriptive controls on stored features, separate from the paper protocol."""

import json
import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
from train_part_match import Network, load
from ranking.part_match import describe, features
from tools.part_evidence import _frames


def controls(folder, checkpoint):
    model = Network(json.loads(checkpoint.read_text()))
    songs = load(folder)
    results = []
    for _, pairs in songs.values():
        for r in [0, 1]:
            context, target = [_frames(pairs[0][0][j]) for j in [r, 1 - r]]

            def score(clip):
                return float(model.score(features(describe(context), describe(clip))))

            baseline = score(target)
            delayed = replace(
                target,
                onset=np.pad(target.onset[:-43], (43, 0)),
                rms=np.pad(target.rms[:-43], (43, 0)),
                chroma=np.pad(target.chroma[:, :-43], ((0, 0), (43, 0))),
            )
            changed = replace(target, chroma=np.roll(target.chroma, 1, axis=0))
            reverse = replace(
                target,
                chroma=target.chroma[:, ::-1],
                onset=target.onset[::-1],
                rms=target.rms[::-1],
            )
            results.append([baseline - score(x) for x in (changed, delayed, reverse)])
    for name, delta in zip(
        ["pitch +1", "delay 43 hops", "reverse"], np.array(results).T
    ):
        print(
            name,
            len(delta),
            "wins",
            int((delta > 1e-5).sum()),
            "ties",
            int((abs(delta) <= 1e-5).sum()),
            "mean difference",
            round(float(delta.mean()), 3),
        )


if __name__ == "__main__":
    controls(Path(sys.argv[1]), Path(sys.argv[2]))
