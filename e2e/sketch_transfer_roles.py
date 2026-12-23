"""Independent instrument check on vocals and drums in the song-transfer study."""

import json
import os
import sys
import zipfile
from collections import Counter
from pathlib import Path
from sketch_listen import source_audio, RATE
from ranking import sketch_match as sm
from ranking.adapters.msclap import MsClapAdapter
from ranking.role_probe import build_probe_from_adapter, CONFIDENCE_THRESHOLD


def check(archive, folder, weights):
    if os.getenv("HF_HUB_OFFLINE") != "1":
        raise RuntimeError("Local cache only")
    encoder = MsClapAdapter()
    probe = build_probe_from_adapter(encoder)
    model = sm.load_model(weights)
    results = {k: Counter() for k in ("vocal", "drums")}
    with zipfile.ZipFile(archive) as z:
        paths = sorted(
            p
            for p in z.namelist()
            if p.startswith("test/") and p.endswith("/vocals.wav")
        )
        for d in json.loads((folder / "songs.json").read_text()):
            y = source_audio(z, paths, dict(d, user="musdb/" + d["user"]))
            v = encoder.encode_audio(y, RATE)
            label, confidence = probe.classify(v)
            role = label if confidence >= CONFIDENCE_THRESHOLD else None
            p = model.route(
                dict(
                    role_hint=role, representations=dict(audio_semantic=dict(vector=v))
                )
            )
            results[d["kind"]].update(
                n=1,
                old_drum=int(role == "percussion"),
                new_drum=int(p.get("role_hint") == "percussion"),
            )
    print(json.dumps(results))


if __name__ == "__main__":
    check(*map(Path, sys.argv[1:]))
