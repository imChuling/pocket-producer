"""Offline FSLD preparation. Neither annotations nor provenance are model inputs."""

import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from ranking.beat_sync import encode_frames, frames

ROOT = Path("research/data/fsld")
NOTES = "c c# d d# e f f# g g# a a# b".split()


def tonal_key(key, mode):
    if key in NOTES and mode in ("min", "maj"):
        return (NOTES.index(key) + (3 if mode == "min" else 0)) % 12


def labels(a, b):
    ratio = np.log2(a["tempo"] / b["tempo"])
    drift = 2 ** abs(ratio - round(ratio)) - 1
    pulse = 1 if drift <= 0.03 else 0 if drift >= 0.09 else None
    if "drums" in (a["kind"], b["kind"]):
        return pulse, 1
    if None in (a["key"], b["key"]):
        return pulse, None
    fifth = ((a["key"] - b["key"]) * 7) % 12
    fifth = min(fifth, 12 - fifth)
    return pulse, 1 if fifth <= 1 else 0 if fifth >= 3 else None


def pair_label(a, b):
    answers = labels(a, b)
    return 0 if 0 in answers else None if None in answers else 1


def partition(docs, held):
    # Connected components by uploader, pack or duplicate decoded content.
    parents = {}

    def root(i):
        parents.setdefault(i, i)
        while parents[i] != i:
            parents[i] = parents[parents[i]]
            i = parents[i]
        return i

    for d in docs:
        for k in ("pack", "digest"):
            parents[root((k, d[k]))] = root(("user", d["user"]))
    test = {root(("pack", p)) for p in held}
    for d in docs:
        group = root(("user", d["user"]))
        dev = (
            int(hashlib.sha256(("sketch16/" + group[1]).encode()).hexdigest(), 16) % 4
            == 0
        )
        d["split"] = "test" if group in test else "dev" if dev else "train"


def kind(m):
    i = m["instrumentation"]
    text = " ".join([m["name"], *m["tags"]]).lower()
    if i["vocal"]:
        return "vocal"
    if i["percussion"] and not any(i[k] for k in ("chords", "melody", "bass")):
        return "drums"
    for label in ("guitar", "piano"):
        if label in text:
            return label
    if not any(i[k] for k in ("melody", "chords", "bass")):
        return None
    return "bass" if i["bass"] else "chords" if i["chords"] else "melody"


def prepare(folder):
    folder.mkdir(exist_ok=True, parents=True)
    items = {
        int(d["item_id"][5:])
        for d in map(json.loads, (ROOT / "items_msclap_packonly.jsonl").open())
        if d["duration_seconds"] >= 6
    }
    held = {
        s.rstrip("/").split("/")[-1]
        for s in json.loads(
            Path("artifacts/heldout-split-packonly/split.json").read_text()
        )["heldout_source_ids"]
    }
    docs = []
    for m in map(json.loads, (ROOT / "manifest.jsonl").open()):
        idx = m["freesound_id"]
        if (
            idx not in items
            or not m["research_ok"]
            or m.get("signature") != "4/4"
            or not kind(m)
        ):
            continue
        try:
            bpm = float(m.get("annotation_bpm") or 0)
        except ValueError:
            continue
        if not 30 <= bpm <= 300 or not m["username"] or not m["pack"]:
            continue
        path = ROOT / f"previews/{idx}.mp3"
        y, sr = sf.read(path, dtype="float32", always_2d=True)
        mono = y.mean(axis=1)
        if len(mono) < 6 * sr:
            continue
        docs.append(
            dict(
                id=idx,
                user=m["username"].lower(),
                pack=m["pack"].rstrip("/").split("/")[-1],
                digest=hashlib.sha256(mono.tobytes()).hexdigest(),
                license=m["license_class"],
                kind=kind(m),
                tempo=bpm,
                key=tonal_key(m["key"], m["mode"]),
            )
        )
    partition(docs, held)
    for i, d in enumerate(docs):
        idx = d["id"]
        out = folder / f"{idx}.json"
        if not out.exists():
            y, sr = sf.read(
                ROOT / f"previews/{idx}.mp3", dtype="float32", always_2d=True
            )
            out.write_text(json.dumps(encode_frames(frames(y.mean(axis=1), sr))))
        if i % 50 == 0:
            print(i, len(docs), flush=True)
    (folder / "index.json").write_text(json.dumps(docs))


if __name__ == "__main__":
    prepare(Path(sys.argv[1]))
