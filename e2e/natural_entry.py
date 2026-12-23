"""Exploratory front-of-accent occurrences on unmodified held-out audio."""

from pathlib import Path
import sys
import json
import zipfile
import numpy as np
import soxr
from part_data import partition, windows, read, SAMPLE_RATE
from preserve_eval import sm, render, finish, summary
from ranking.beat_sync import frames, encode_frames, decode_frames


def entry(v, b, sr):
    # Fixed 20 ms hop. Detect a new vocal phrase after at least 200 ms
    # of relative quiet, followed by a salient rise in the accompaniment.
    def energy(x):
        return np.sqrt((x.reshape(-1, sr // 50) ** 2).mean(1))

    volume = energy(v)
    if volume.max() < 0.01:
        return None
    db = np.log(0.002 + energy(b))
    attacks = np.diff(db, prepend=db[0])
    strong = attacks > max(0.16, np.quantile(attacks, 0.94))
    for i in range(55, 446):
        if (
            volume[i] > 0.12 * volume.max()
            and volume[i - 10 : i].max() < 0.09 * volume.max()
            and volume[i : i + 8].mean() > 0.09 * volume.max()
        ):
            following = np.flatnonzero(strong[i - 3 : i + 41]) - 3
            if len(following) and following[0] >= 9:
                return i, int(following[0])
    return None


def run(archive, old, new):
    heads = [sm.load_model(p).library.harmonic for p in (old, new)]
    rows = []
    available = selected = 0
    with zipfile.ZipFile(archive) as z:
        for i, path in enumerate(partition(z.namelist())["test"]):
            voice, sr = read(z, path)
            starts = list(windows(voice, sr, 7))
            if len(starts) < 7:
                continue
            available += 1
            t = slice(starts[-1] * sr, (starts[-1] + 20) * sr)
            v = voice[t]
            mix, rate = read(z, path.replace("vocals.wav", "mixture.wav"))
            assert sr == rate
            b = mix[t] - v
            found = entry(v, b, sr)
            if not found:
                continue
            selected += 1
            start = (found[0] - 5) * (sr // 50)

            def encode(y, shift):
                clip = y[start - shift : start - shift + 10 * sr]
                assert len(clip) == 10 * sr
                f = frames(soxr.resample(clip, sr, SAMPLE_RATE), SAMPLE_RATE, bass=True)
                return decode_frames(encode_frames(f))

            a = encode(v, 0)
            lag = (0.36, -0.49, 0.75, -0.67)[i % 4]
            native, offset = encode(b, 0), encode(b, round(lag * sr))
            if not all(render(heads[0], a, x) for x in (native, offset)):
                continue
            sample = []
            for h in heads:
                s, m, p = finish(h, a, native, render(h, a, native))
                keep = m == 0 and not any(p)
                _, ms, path = finish(h, a, offset, render(h, a, offset))
                err = np.mean(abs(ms + np.array(path[:4]) + 1000 * lag))
                sample.append(
                    [
                        keep,
                        keep and s == 0,
                        err <= 232,
                        (ms != 0 or any(path)) and err > 232,
                        err,
                    ]
                )
            rows.append(sample)
            print("matched", len(rows), flush=True)
    x = np.array(rows)
    result = dict(available=available, selected=selected, n=len(rows))
    if rows:
        result.update(
            counts=x[:, :, :4].sum(0).astype(int).tolist(),
            mae=x[:, :, 4].mean(0).round(1).tolist(),
            gains=summary(x[:, 0, 4] - x[:, 1, 4]),
        )
    print("natural", json.dumps(result))


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
