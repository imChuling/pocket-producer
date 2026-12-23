"""Build private local features for the cross-part experiment. No network."""

import argparse
import hashlib
import io
import json
import os
import re
import sys
import zipfile
from pathlib import Path

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from ranking.beat_sync import SAMPLE_RATE, encode_frames, frames


def artist(name):
    return re.sub(r"[^a-z0-9]", "", name.split("/")[1].split(" - ")[0].casefold())


def partition(paths):
    names = sorted(p for p in paths if p.endswith("/vocals.wav"))
    test = [p for p in names if p.startswith("test/")]
    excluded = set(map(artist, test))
    rest = [p for p in names if p.startswith("train/") and artist(p) not in excluded]
    dev = set(
        sorted(set(map(artist, rest)), key=lambda x: hashlib.sha256(x.encode()).digest())[:13]
    )
    return {
        "fit": [p for p in rest if artist(p) not in dev],
        "dev": [p for p in rest if artist(p) in dev],
        "test": test,
    }


def windows(voice, rate, count):
    energy = (voice[: len(voice) // rate * rate].reshape(-1, rate) ** 2).mean(axis=1)
    level = np.convolve(energy, np.ones(20), "valid")
    for _ in range(count):
        i = int(level.argmax())
        if level[i] < 1e-7:
            break
        yield i
        level[max(0, i - 19) : i + 20] = 0


def read(z, name):
    y, sr = sf.read(io.BytesIO(z.read(name)), dtype="float32", always_2d=True)
    return y.mean(axis=1), sr


def extract(signals, rate, model, probe):
    import soxr

    docs = []
    for y in signals:
        y = soxr.resample(y, rate, SAMPLE_RATE)
        rec = encode_frames(frames(y, SAMPLE_RATE))
        if not rec:
            return None
        doc = {"type": "audio", "representations": {"beat_frames": rec}}
        if model is not None:
            from ranking.role_probe import CONFIDENCE_THRESHOLD
            from tools.audio_features import _measure

            f = _measure(y, SAMPLE_RATE)
            key = f.get("estimated_key")
            vec = model.encode_audio(y, SAMPLE_RATE).tolist()
            label, conf = probe.classify(vec)
            hint = label if conf >= CONFIDENCE_THRESHOLD else None
            doc.update(
                bpm=f.get("bpm"),
                key=key + "m" if key and f.get("estimated_mode") == "minor" else key,
                tags=[hint] if hint else [],
                role_hint=hint,
            )
            doc["representations"]["audio_semantic"] = {"vector": vec}
        docs.append(doc)
    return docs


def build(args):
    if os.getenv("HF_HUB_OFFLINE") != "1":
        raise RuntimeError("Set HF_HUB_OFFLINE=1")
    model = probe = None
    with zipfile.ZipFile(args.archive) as z:
        parts = partition(z.namelist())
        print({name: len(tracks) for name, tracks in parts.items()}, flush=True)
        for split in args.splits:
            folder = args.cache / split
            folder.mkdir(parents=True, exist_ok=True)
            if split != "fit" and model is None:
                import torch
                from ranking.adapters.msclap import MsClapAdapter
                from ranking.role_probe import build_probe_from_adapter

                torch.set_num_threads(2)
                model = MsClapAdapter()
                probe = build_probe_from_adapter(model)
            for i, path in enumerate(parts[split]):
                dest = folder / (hashlib.sha256(path.encode()).hexdigest() + ".json")
                if dest.exists():
                    continue
                voice, sr = read(z, path)
                mix, sr2 = read(z, path.replace("vocals.wav", "mixture.wav"))
                assert sr == sr2 and len(voice) == len(mix)
                samples = []
                for start in windows(voice, sr, 3 if split == "fit" else 1):
                    pair = []
                    for t in [start, start + 10]:
                        section = slice(t * sr, (t + 10) * sr)
                        v = voice[section]
                        result = extract(
                            [v, mix[section] - v], sr, None if split == "fit" else model, probe
                        )
                        if result:
                            pair.append(result)
                    if len(pair) == 2:
                        samples.append(pair)
                dest.write_text(
                    json.dumps({"artist": artist(path), "pairs": samples}, allow_nan=False)
                )
                print(split, i + 1, len(samples), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive")
    parser.add_argument("cache", type=Path)
    parser.add_argument("splits", nargs="+", choices=["fit", "dev", "test"])
    build(parser.parse_args())
