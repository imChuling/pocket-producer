"""Shared expressive tempo vs independent change. Local waveform stress test."""

import sys
import json
import zipfile
from pathlib import Path

import numpy as np
import soxr
from part_data import read, windows, partition, extract, SAMPLE_RATE
from preserve_eval import render, finish, sm, _frames, summary


def run(archive, old, new):
    import librosa

    heads = [sm.load_model(p).library.harmonic for p in (old, new)]
    samples = []
    with zipfile.ZipFile(archive) as z:
        for i, path in enumerate(partition(z.namelist())["test"]):
            raw, sr = read(z, path)
            starts = list(windows(raw, sr, 6))
            if len(starts) < 6:
                continue
            start = starts[-1]
            assert all(abs(start - t) >= 20 for t in starts[:-1])
            mixed, s = read(z, path.replace("vocals.wav", "mixture.wav"))
            assert s == sr
            t = slice(start * sr, (start + 10) * sr)
            # Different durations, same time map for the intentional performance.
            rate = 1 + (-1) ** i * 0.06

            def bend(y):
                y = soxr.resample(y, sr, SAMPLE_RATE)
                return np.concatenate(
                    [
                        librosa.effects.time_stretch(u, rate=r)
                        for u, r in zip(np.split(y, 2), (rate, 2 - rate))
                    ]
                )

            v, b = bend(raw[t]), bend(mixed[t] - raw[t])
            pitch = (2, -1, -3, 4)[i % 4]
            lag = (0.37, -0.58, 0.83, -0.41)[(i // 4) % 4]
            c = librosa.effects.pitch_shift(b, sr=SAMPLE_RATE, n_steps=pitch)
            delay = round(lag * SAMPLE_RATE)
            c = np.pad(c, (max(0, delay), max(0, -delay)))[max(0, -delay) :][: len(b)]
            docs = extract([v, b, c], SAMPLE_RATE, None, None)
            if not docs:
                continue
            a, b, c = map(_frames, docs)
            if not render(heads[0], a, b) or not render(heads[0], a, c):
                continue
            pair = []
            for h in heads:
                step, m, curve = finish(h, a, b, render(h, a, b))
                s, ms, warp = finish(h, a, c, render(h, a, c))
                time = np.mean(abs(ms + np.array(warp[:4]) + lag * 1000))
                pair.append(
                    [
                        step == 0,
                        m == 0 and not any(curve),
                        step == m == 0 and not any(curve),
                        (pitch + s) % 12 == 0,
                        time <= 232,
                        (pitch + s) % 12 == 0 and time <= 232,
                        time,
                    ]
                )
            samples.append(pair)
            print(i + 1, flush=True)
    x = np.array(samples)
    print(
        "shared",
        json.dumps(
            dict(
                n=len(x),
                counts=x[:, :, :6].sum(0).astype(int).tolist(),
                mae=x[:, :, 6].mean(0).round(2).tolist(),
                delta=summary(x[:, 1, 6] - x[:, 0, 6]),
            )
        ),
    )


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
