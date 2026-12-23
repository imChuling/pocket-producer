"""Held-out rendered stems, no fitting. Separate simulated melody from piano or guitar."""

from pathlib import Path
import json
import sys

import numpy as np
import soundfile as sf
import soxr
import yaml
from melody_data import hum, extract, SAMPLE_RATE
from preserve_eval import native, sm, _frames


def pairs(root):
    for track in sorted(root.glob("Track*")):
        parts = yaml.safe_load((track / "metadata.yaml").read_text())["stems"]
        clips = {}
        for path in sorted((track / "stems").glob("*.wav")):
            inst = parts[path.stem]
            kind = inst["inst_class"]
            if inst["is_drum"] or kind not in {
                "Piano",
                "Guitar",
                "Pipe",
                "Reed",
                "Brass",
                "Synth Lead",
                "Strings",
                "Strings (continued)",
                "Organ",
            }:
                continue
            y, sr = sf.read(path, dtype="float32", always_2d=True)
            assert sr == 16000
            clips.setdefault(kind, []).append(y.mean(1))
        for kind in ("Piano", "Guitar"):
            # Choose by shared energy only. At most one pair per track per instrument.
            best = 0
            for name, group in clips.items():
                if name in ("Piano", "Guitar"):
                    continue
                for melody in group:
                    for right in clips.get(kind, []):
                        n = min(len(right), len(melody)) // sr

                        def energy(y):
                            return np.convolve(
                                (y[: n * sr].reshape(n, sr) ** 2).mean(1),
                                np.ones(10),
                                "valid",
                            )

                        overlap = energy(melody) * energy(right)
                        if overlap.max() > best:
                            start = int(overlap.argmax()) * sr
                            t = slice(start, start + 10 * sr)
                            y, z = melody[t], right[t]
                            best = overlap.max()
            if best > 0:
                docs = extract(
                    [
                        hum(soxr.resample(y, sr, SAMPLE_RATE)),
                        soxr.resample(z, sr, SAMPLE_RATE),
                    ],
                    SAMPLE_RATE,
                    None,
                    None,
                )
                if docs:
                    yield kind, tuple(map(_frames, docs))


if __name__ == "__main__":
    root, old, new = map(Path, sys.argv[1:])
    rows = list(pairs(root))
    for name in ("Piano", "Guitar"):
        group = [v for k, v in rows if k == name]
        print(
            name,
            json.dumps(
                [
                    len(group),
                    *[
                        native(group, sm.load_model(path).library.harmonic)
                        for path in (old, new)
                    ],
                ]
            ),
        )
