"""Compare relative-major and full tonic/mode predictions against held-out loop tags."""

import json
from pathlib import Path
import sys
from dataclasses import replace
import soundfile as sf
import numpy as np
from train_context import read, sm
from sketch_data import ROOT, NOTES
from ranking import functional as fn, harmonic_search as hs, beat_sync, preserve


def run(folder, extra, old):
    from ranking import intent_fit

    guard = sm.load_model(old).library.harmonic.melody.guard
    intent = guard.joint.intent
    weights = guard.key
    labels = {
        m["freesound_id"]: m for m in map(json.loads, (ROOT / "manifest.jsonl").open())
    }
    groups = {}
    for row in read(folder, extra, "test") + read(extra, extra, "transfer"):
        if row["kind"] not in ("guitar", "piano", "vocal") or row["key"] is None:
            continue
        y, sr = sf.read(
            ROOT / "previews" / (str(row["id"]) + ".mp3"),
            dtype="float32",
            always_2d=True,
        )
        c = beat_sync.decode_frames(
            beat_sync.encode_frames(beat_sync.frames(y.mean(1), sr, bass=True))
        )
        view = hs.profile(c)
        if view is None:
            continue
        base = preserve.keys(c, weights).argmax()
        preds = [fn.observation(x, view) for x in (replace(c, bass=None), c)]
        label = labels[row["id"]]
        tonic = NOTES.index(label["key"])
        minor = label["mode"] == "min"
        assert row["key"] == (tonic + minor * 3) % 12
        counts = [base == row["key"]]
        for p in preds:
            m = p["mode"] == "minor"
            counts.extend(
                [
                    (p["tonic"] + 3 * m) % 12 == row["key"],
                    p["tonic"] == tonic and m == minor,
                ]
            )
        target = (tonic, "minor" if minor else "major")
        for scale in (base, row["key"]):
            decision = fn.relative_mode(preds[1]["key"], scale)
            counts.extend([decision is not None, decision == target])
        counts.append((base, "major") == target)
        if intent:
            prob = intent_fit.tonic(view, intent.key, weights, intent.scale)
            ranked = prob.reshape(2, 12)
            scale = int((ranked[0] + np.roll(ranked[1], 3)).argmax())
            outlook = fn.observation(c, view, prob)
            m = outlook["mode"] == "minor"
            counts.extend(
                [
                    scale == row["key"],
                    int(prob.argmax()) == tonic + 12 * minor,
                    (outlook["tonic"] + 3 * m) % 12 == row["key"],
                    (outlook["tonic"], outlook["mode"]) == target,
                ]
            )
        groups.setdefault(row["split"] + "_" + row["kind"], []).append(counts)
    print(
        "keys",
        json.dumps(
            {
                k: dict(n=len(rows), hits=np.sum(rows, axis=0).tolist())
                for k, rows in groups.items()
            }
        ),
    )


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
