"""Local development diagnostic. Run from repo root, with no network or audio exports."""
import argparse
import io
import json
import sys
import zipfile
from collections import defaultdict
from pathlib import Path
from statistics import median

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from tools.audio_features import _measure  # noqa: E402
from tools.music_evidence import listen  # noqa: E402

GROUPS = {
    "voice": [476479, 476480, 443421, 347751, 183663, 183661, 183416, 183639],
    "guitar": [151009, 151006, 339982, 344690, 365795, 39704, 39870, 329726],
    "keys": [25489, 270693, 270723, 270724, 270727, 270777, 132050, 238748],
    "drums": [101895, 431874, 340482, 340483, 340484, 185615, 167175, 167180],
}


CHECK = {
    "voice": [181952, 203532, 203977, 431184],
    "guitar": [1376, 1377, 443950, 151007],
    "keys": [32158, 176929, 26088, 371966],
    "drums": [198035, 223457, 385676, 426034],
}


def examples(archive, groups=GROUPS):
    root = Path("research/data/fsld")
    held = json.loads(Path("artifacts/heldout-split-packonly/split.json").read_text())
    excluded = {p.rstrip("/").split("/")[-1] for p in held["heldout_source_ids"]}
    lines = (root / "manifest.jsonl").read_text().splitlines()
    meta = {m["freesound_id"]: m for m in map(json.loads, lines)}
    annotations = defaultdict(list)
    for path in sorted((root / "annotations").glob("*/sound-*.json")):
        label = json.loads(path.read_text())
        if not label.get("discard"):
            annotations[int(path.stem.split("-")[1])].append(label)
    for family, ids in groups.items():
        for i in ids:
            m = meta[i]
            assert m["research_ok"] and m["pack"].rstrip("/").split("/")[-1] not in excluded
            y, sr = sf.read(root / f"previews/{i}.mp3", dtype="float32", always_2d=True)
            yield family, i, y.mean(axis=1), sr, annotations[i]
    if archive:
        with zipfile.ZipFile(archive) as z:
            tracks = sorted(n for n in z.namelist() if "train/" in n and n.endswith("/vocals.wav"))
            assert len(tracks) >= 4
            for n in tracks[:4]:
                for family, stem in [("voice", "vocals.wav"), ("drums", "drums.wav")]:
                    name = n.replace("vocals.wav", stem)
                    y, sr = sf.read(io.BytesIO(z.read(name)), dtype="float32", always_2d=True)
                    y = y.mean(axis=1)
                    energy = (y[:len(y)//sr*sr].reshape(-1, sr)**2).mean(axis=1)
                    start = np.convolve(energy, np.ones(12), "valid").argmax() * sr
                    yield family, name, y[start:start+12*sr], sr, []


def main():
    import librosa

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--musdb", type=Path)
    parser.add_argument("--graphs", nargs=2, type=Path)
    parser.add_argument("--check", action="store_true", help="Run the additional 16 clips")
    args = parser.parse_args()
    if args.graphs:
        from ranking.adapters.audio_graph import load_audio_graph

        adapter = load_audio_graph(*args.graphs)
        labels = adapter.encode_text(["a recording of human vocals or beatboxing",
                                      "a recording of acoustic or electric guitar",
                                      "a recording of piano or electric piano",
                                      "a recording of a drum kit playing a beat"])
    for family, item, y, sr, annotations in examples(args.musdb, CHECK if args.check else GROUPS):
        votes = [float(a["bpm"]) for a in annotations if a.get("defined_tempo") and a.get("bpm")]
        ref = median(votes) if votes else None
        if ref and sum(abs(v/ref-1) <= .04 for v in votes) <= len(annotations)/2:
            ref = None
        pcm = librosa.resample(y, orig_sr=sr, target_sr=22050)
        features = _measure(pcm, 22050)
        result = dict(family=family, item=item, reference=ref, votes=votes,
                      keys=[[a.get("key"), a.get("mode")] for a in annotations],
                      key=[features["estimated_key"], features["estimated_mode"]],
                      seconds=features["duration_sec"], bpm=features["bpm"], **features["rhythm"],
                      intervals=listen(pcm, 22050)["intervals"])
        if ref and features["bpm"]:
            result["correct"] = abs(features["bpm"]/ref-1) <= .04
        if args.graphs:
            result["clap"] = list(GROUPS)[int(np.argmax(labels @ adapter.encode_audio(y, sr)))]
        print(json.dumps(result), flush=True)


if __name__ == "__main__":
    main()
