"""Frozen local regression, transfer and scale checks."""

import sys
import json
import hashlib
from pathlib import Path

import numpy as np
from train_library import read, sm, load, contrasts
from recall_eval import paired
from sketch_data import ROOT, kind, tonal_key, sf, encode_frames, frames
from recall_data import independent, extend


def unseen(folder, extra, output):
    previous = sum(
        [json.loads((p / "index.json").read_text()) for p in (folder, extra)], []
    )
    accept = independent(previous)
    hints = json.loads((extra / "hints.json").read_text())
    rows = []
    output.mkdir(exist_ok=True)
    for m in map(json.loads, (ROOT / "manifest.jsonl").open()):
        i = m["freesound_id"]
        if (
            str(i) not in hints
            or not m["research_ok"]
            or not kind(m)
            or m.get("signature") != "4/4"
            or not m["username"]
            or not m["pack"]
        ):
            continue
        user = m["username"].lower()
        pack = m["pack"].rstrip("/").split("/")[-1]
        if not accept(user, pack, None):
            continue
        try:
            tempo = float(m.get("annotation_bpm") or 0)
        except ValueError:
            continue
        if not 30 <= tempo <= 300:
            continue
        x, sr = sf.read(ROOT / f"previews/{i}.mp3", dtype="float32", always_2d=True)
        y = x.mean(axis=1)
        digest = hashlib.sha256(y.tobytes()).hexdigest()
        if not accept(user, pack, digest) or len(y) < sr:
            continue
        rows.append(
            dict(
                id=i,
                user=user,
                pack=pack,
                digest=digest,
                kind=kind(m),
                tempo=tempo,
                key=tonal_key(m["key"], m["mode"]),
                split="reserve",
            )
        )
        (output / f"{i}.json").write_text(
            json.dumps(encode_frames(frames(extend(y, sr), sr)))
        )
    (output / "index.json").write_text(json.dumps(rows))
    return read(output, extra, "reserve")


def run(folder, extra, parts, old, new, output):
    m = sm.load_model(new)
    models = [sm.load_model(old), m]
    print("sha256", hashlib.sha256(new.read_bytes()).hexdigest())
    test = load(parts / "test")
    assert not {a for a, _ in test.values()} & {
        a for a, _ in load(parts / "fit").values()
    }
    w = m.library.sequence[:-1]
    delta = [np.mean((x[:, 0] - x[:, 1]) @ w) for x in contrasts(test)]
    print("song_wins", int(np.sum(np.array(delta) > 0)), len(delta))
    history = read(folder, extra, "test")
    transfer = read(extra, extra, "transfer")
    reserve = unseen(folder, extra, output)
    print("reserve", len(reserve))
    if m.library.mix:
        combined = history + transfer + reserve
        res = paired(combined, models, 200, combined, previous_limit=100)
        print(
            "mixed200",
            json.dumps(
                dict(
                    r17=res["r16"],
                    r18=res["r17"],
                    delta_ci=res["delta_ci"],
                    users=res["users"],
                )
            ),
            flush=True,
        )
    for name, q, c, n in [
        ("reserve32", reserve, history, 32),
        ("history32", history, history, 32),
        ("transfer32", transfer, transfer, 32),
        ("history100", history, history, 100),
    ]:
        if q:
            res = paired(q, models, n, c)
            print(
                name,
                json.dumps(
                    dict(
                        r17=res["r16"],
                        r18=res["r17"],
                        delta_ci=res["delta_ci"],
                        users=res["users"],
                    )
                ),
                flush=True,
            )


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
