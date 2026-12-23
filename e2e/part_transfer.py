"""Instrumental transfer check only. Never used to select checkpoints."""

import json
import os
import sys
from pathlib import Path

import soundfile as sf
import yaml
from part_data import extract, windows
from ranking.part_match import Network, describe
from tools.part_evidence import _frames
from train_part_match import evaluate


def run(folder, checkpoint):
    if os.getenv("HF_HUB_OFFLINE") != "1":
        raise RuntimeError("Use cached weights only")
    import torch
    from ranking.adapters.msclap import MsClapAdapter
    from ranking.role_probe import build_probe_from_adapter

    torch.set_num_threads(2)
    model = MsClapAdapter()
    probe = build_probe_from_adapter(model)
    net = Network(json.loads(checkpoint.read_text()))
    songs = {}
    for track in sorted(folder.glob("Track*")):
        meta = yaml.safe_load((track / "metadata.yaml").read_text())["stems"]
        parts = [[], []]
        for p in sorted((track / "stems").glob("*.wav")):
            y, sr = sf.read(p, dtype="float32", always_2d=True)
            assert sr == 16000
            group = int(meta[p.stem]["inst_class"] not in ("Piano", "Guitar"))
            parts[group].append(y.mean(axis=1))
        size = min(len(y) for group in parts for y in group)
        x, y = [sum(a[:size] for a in group) for group in parts]
        for start in windows(x, sr, 1):
            pair = []
            for t in [start, start + 10]:
                ds = extract(
                    [a[t * sr : (t + 10) * sr] for a in (x, y)], sr, model, probe
                )
                if ds and all(describe(_frames(d)) is not None for d in ds):
                    pair.append(ds)
            if len(pair) == 2:
                songs[track.name] = (track.name, [pair])
        print(track.name, len(songs), flush=True)
    print("transfer", json.dumps(evaluate(songs, net)))


if __name__ == "__main__":
    run(Path(sys.argv[1]), Path(sys.argv[2]))
