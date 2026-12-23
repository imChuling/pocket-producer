"""Frozen paired automatic serving replay. Audio labels never enter candidate docs."""

import hashlib
import json
import sys
from pathlib import Path
from collections import Counter
import numpy as np
from train_recall import read, sm
from train_sketch import pools
from ranking.cross_role import find_fits
from ranking.fusion_ranker import load_weights
from ranking.grouping import resolve_artifact


def paired(data, models, size, candidates=None, *, previous_limit=None):
    rng = np.random.default_rng(1701)
    weights = load_weights(resolve_artifact("artifacts/fusion-deploy/weights.json"))[
        "weights"
    ]
    totals = [Counter(), Counter()]
    changes = []
    for q, neg, pos in pools(
        data, candidates if candidates is not None else data, size
    ):
        poslist = neg[1:] + [pos] if pos else []
        rng.shuffle(poslist)
        rng.shuffle(neg)
        outcomes = []
        for counts, m in zip(totals, models):

            def predict(peers):
                if previous_limit and m is models[0]:
                    peers = peers[:previous_limit]
                return find_fits(q["doc"], [p["doc"] for p in peers], weights, sketch=m)

            false = bool(predict(neg))
            counts.update(absent=1, false_any=int(false))
            correct = None
            if pos:
                hits = predict(poslist)
                truth = pos["doc"]["_id"]
                correct = int(any(r["id"] == truth for r in hits))
                if previous_limit and pos not in poslist[:previous_limit]:
                    counts.update(outside=1, recovered=correct)
                counts.update(
                    present=1,
                    offered=int(bool(hits)),
                    correct_first=int(bool(hits) and hits[0]["id"] == truth),
                    correct_any=correct,
                )
            outcomes.append([correct, int(false)])
        changes.append((q["user"], outcomes))
    # Paired uploader bootstrap, fixed candidate pools.
    delta = {}
    for k, name in enumerate(("recall", "false_any")):
        blocks = {}
        for u, (a, b) in changes:
            if a[k] is not None:
                blocks.setdefault(u, []).append(b[k] - a[k])
        vals = np.array([[sum(row), len(row)] for row in blocks.values()])
        draws = vals[rng.integers(len(vals), size=(5000, len(vals)))].sum(axis=1)
        delta[name] = (
            np.quantile(draws[:, 0] / draws[:, 1], [0.025, 0.975]).round(4).tolist()
        )
    return dict(
        r16=totals[0],
        r17=totals[1],
        delta_ci=delta,
        users=len(set(d["user"] for d in data)),
    )


def run(folder, extra, old, new):
    models = [sm.load_model(p) for p in (old, new)]
    print("sha256", hashlib.sha256(new.read_bytes()).hexdigest(), flush=True)
    for name, split, size in [
        ("fresh", "transfer", 8),
        ("history", "test", 8),
        ("stress", "test", 32),
        ("fresh32", "transfer", 32),
    ]:
        data = read(extra if split == "transfer" else folder, extra, split)
        print(name, json.dumps(paired(data, models, size)), flush=True)
    # Controlled transfer with supplied roles. Unit vectors for eligibility only.
    songs = json.loads((folder.parent / "songs.json").read_text())
    for d in songs:
        d.update(
            user="musdb/" + d["user"],
            pack=str(d["id"]),
            digest=str(d["id"]),
            doc=dict(
                _id=str(d["id"]),
                type="audio",
                tags=[d["kind"]],
                user_edited_fields=["tags"],
                representations=dict(
                    beat_frames=d["record"], audio_semantic=dict(vector=[1.0, 0.0])
                ),
            ),
        )
    voice, drums = [[d for d in songs if d["kind"] == k] for k in ("vocal", "drums")]
    print("songs", json.dumps(paired(voice, models, 8, drums)), flush=True)


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
