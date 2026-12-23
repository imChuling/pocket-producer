"""Measured soft chord evidence. Evaluation-only ablation, never used for selection."""

from copy import deepcopy
import sys
import json
from pathlib import Path
import numpy as np
from scipy.special import softmax
from preserve_eval import sm, hs, summary, cross, _frames, instruments
from ranking.joint_fit import observed, infer


def run(fs, folder, path):
    head = sm.load_model(path).library.harmonic
    blank = deepcopy(head)
    joint = head.melody.guard.joint
    ablated = blank.melody.guard.joint
    # Remove latent chord channels from the 132-way scoring and final ranking.
    ablated.weights[-4:] = 0
    ablated.ranking[-4:] = 0
    assert np.any(joint.weights[-4:] != ablated.weights[-4:])
    pairs = [
        list(map(_frames, json.loads(f.read_text())))[:2]
        for f in sorted(folder.glob("*.json"))
    ]
    scores = []
    for a, b in pairs:
        if not hs.profile(a) or not hs.profile(b):
            continue
        x, pred = head.melody.encode(a)
        target = observed(hs.profile(b)).reshape(-1, 24)
        post = infer(x, joint.chords).reshape(-1, 24)
        prior = softmax(6 * (pred @ hs.TRIADS.T), axis=1)

        def sim(p):
            return np.mean(
                (
                    hs.unit(p - p.mean(1, keepdims=True))
                    * hs.unit(target - target.mean(1, keepdims=True))
                ).sum(1)
            )

        scores.append(
            [
                sim(prior),
                sim(np.broadcast_to(post.mean(0), post.shape)),
                sim(post[::-1]),
                sim(post),
            ]
        )
    scores = np.array(scores)
    print(
        "chords",
        json.dumps(
            dict(
                n=len(scores),
                mean=scores.mean(0).round(5).tolist(),
                vs_static=summary(scores[:, 3] - scores[:, 1]),
                vs_projected=summary(scores[:, 3] - scores[:, 0]),
            )
        ),
    )
    piano = [r for r in instruments(fs, "test") if r[0] == "piano"]
    print("piano", json.dumps(cross(pairs, piano, [blank, head])))


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
