"""Reserve short-loop transfer sources and cache the unchanged automatic role probe."""

import hashlib
import json
import os
import sys
from pathlib import Path

import numpy as np
import soundfile as sf
from sketch_data import ROOT, kind, tonal_key, encode_frames, frames


def independent(records):
    used = [{r[k] for r in records} for k in ("user", "pack", "digest")]
    return lambda *keys: all(x not in seen for x, seen in zip(keys, used, strict=True))


def extend(x, sr):
    return np.tile(x, 1 + sr * 10 // len(x))[: 10 * sr]


def prepare(previous, output):
    if os.getenv("HF_HUB_OFFLINE") != "1":
        raise RuntimeError("Require cached model")
    from ranking.role_probe import build_probe_from_adapter, CONFIDENCE_THRESHOLD
    from ranking.adapters.msclap import MsClapAdapter

    output.mkdir(exist_ok=True, parents=True)
    vectors = {
        int(r["item_id"][5:]): r["embedding"]
        for r in map(json.loads, (ROOT / "items_msclap_packonly.jsonl").open())
    }
    probe = build_probe_from_adapter(MsClapAdapter())
    hints = {}
    for i, v in vectors.items():
        label, c = probe.classify(v)
        hints[i] = label if c >= CONFIDENCE_THRESHOLD else None
    (output / "hints.json").write_text(json.dumps(hints))
    ok = independent(json.loads((previous / "index.json").read_text()))
    docs = []
    for m in map(json.loads, (ROOT / "manifest.jsonl").open()):
        i = m["freesound_id"]
        if (
            i not in vectors
            or not m["research_ok"]
            or not m["well_cut"]
            or m.get("signature") != "4/4"
            or not kind(m)
        ):
            continue
        user = m["username"].lower()
        pack = m["pack"].rstrip("/").split("/")[-1]
        if not ok(user, pack, None):
            continue
        try:
            bpm = float(m.get("annotation_bpm") or 0)
        except ValueError:
            continue
        if not 30 <= bpm <= 300:
            continue
        x, sr = sf.read(ROOT / f"previews/{i}.mp3", dtype="float32", always_2d=True)
        y = x.mean(axis=1)
        digest = hashlib.sha256(y.tobytes()).hexdigest()
        if not 2 * sr <= len(y) < 6 * sr or not ok(user, pack, digest):
            continue
        docs.append(
            dict(
                id=i,
                user=user,
                pack=pack,
                digest=digest,
                license=m["license_class"],
                kind=kind(m),
                tempo=bpm,
                key=tonal_key(m["key"], m["mode"]),
                split="transfer",
            )
        )
        record = encode_frames(frames(extend(y, sr), sr))
        (output / f"{i}.json").write_text(json.dumps(record))
    (output / "index.json").write_text(json.dumps(docs))
    print("transfer", len(docs), len(set(d["user"] for d in docs)))


if __name__ == "__main__":
    prepare(*map(Path, sys.argv[1:]))
