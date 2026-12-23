"""Post-freeze automatic-role serving replay and tempo-controlled tonal check."""

import json
import os
import sys
from collections import Counter
from pathlib import Path
import numpy as np
from train_sketch import pm, sm, usable, rows, pools, allowed, scores
from sketch_data import labels, ROOT
from ranking.cross_role import find_fits
from ranking.fusion_ranker import load_weights
from ranking.grouping import resolve_artifact
from ranking.role_probe import build_probe_from_adapter, CONFIDENCE_THRESHOLD
from ranking.adapters.msclap import MsClapAdapter


def audit(folder, checkpoint):
    if os.getenv("HF_HUB_OFFLINE") != "1":
        raise RuntimeError("Local cache only")
    model = sm.load_model(checkpoint)
    old = pm.Network(json.loads(Path(".local-models/part-match-v1.json").read_text()))
    data = usable(rows(folder, "test"))
    raw = {r["id"]: r["record"] for r in rows(folder, "test")}
    weights = load_weights(resolve_artifact("artifacts/fusion-deploy/weights.json"))[
        "weights"
    ]
    vectors = {
        int(r["item_id"][5:]): r["embedding"]
        for r in map(json.loads, (ROOT / "items_msclap_packonly.jsonl").open())
    }
    probe = build_probe_from_adapter(MsClapAdapter())
    rng = np.random.default_rng(160)
    docs = {}
    for d, n in zip(data, rng.permutation(len(data))):
        i = d["id"]
        label, conf = probe.classify(vectors[i])
        hint = label if conf >= CONFIDENCE_THRESHOLD else None
        docs[i] = dict(
            _id=str(n),
            type="audio",
            tags=[hint] if hint else [],
            role_hint=hint,
            representations=dict(
                beat_frames=raw[i], audio_semantic=dict(vector=vectors[i])
            ),
        )
    result = {}
    for name, kwargs in [("v1", dict(network=old)), ("across", dict(sketch=model))]:
        counts = Counter()
        for q, neg, pos in pools(data, data):

            def rank(choices):
                peers = [docs[p["id"]] for p in choices]
                rng.shuffle(peers)
                return find_fits(docs[q["id"]], peers, weights, **kwargs)

            counts.update(absent=1, false_any=int(bool(rank(neg))))
            if pos:
                hits = rank(neg[1:] + [pos])
                truth = docs[pos["id"]]["_id"]
                counts.update(
                    present=1,
                    offered=int(bool(hits)),
                    correct_first=int(bool(hits) and hits[0]["id"] == truth),
                    correct_any=int(any(h["id"] == truth for h in hits)),
                )
        result[name] = counts
    pitched = [d for d in data if d["kind"] != "drums"]
    counts = Counter()
    for q in pitched:
        options = [c for c in pitched if allowed(q, c)]
        pos = [c for c in options if labels(q, c) == (1, 1)]
        neg = [c for c in options if labels(q, c) == (1, 0)]
        if not pos or not neg:
            continue
        a, b = [p[rng.integers(len(p))] for p in (pos, neg)]
        full = scores(q, [a, b], model)
        pulse = [model.score(sm.compare(q["x"], c["x"]), True) for c in (a, b)]
        base = old.score(pm.feature_grid([q["y"]], [c["y"] for c in (a, b)]))[0]
        counts.update(
            n=1,
            full=int(full[0] > full[1]),
            pulse=int(pulse[0] > pulse[1]),
            v1=int(base[0] > base[1]),
        )
    result["tempo_controlled"] = counts
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    audit(Path(sys.argv[1]), Path(sys.argv[2]))
