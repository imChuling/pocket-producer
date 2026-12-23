"""Natural margins on eighth windows. Never append zeros to the delayed backing."""

import json
import sys
from pathlib import Path
import zipfile

import numpy as np
from part_data import partition, read, windows, extract
from preserve_eval import sm, render, finish, _frames, summary


def run(archive, old, new, window=8):
    import librosa

    heads = [sm.load_model(path).library.harmonic for path in (old, new)]
    rows = []
    available = 0
    with zipfile.ZipFile(archive) as z:
        for i, path in enumerate(partition(z.namelist())["test"]):
            v, sr = read(z, path)
            starts = list(windows(v, sr, window))
            if len(starts) < window:
                continue
            available += 1
            assert min(abs(starts[-1] - j) for j in starts[:-1]) >= 20
            mix, rate = read(z, path.replace("vocals.wav", "mixture.wav"))
            assert sr == rate
            start = (starts[-1] + (10 if window == 3 else 5)) * sr
            pitch = (2, -3, 1, -2, 4)[i % 5]
            lag = (0.39, -0.63, -0.86, 0.54)[(i // 3) % 4]
            shift = round(lag * sr)
            if start + 11 * sr - shift > len(v):
                continue
            b = mix - v

            def cut(y, offset):
                return y[start - offset : start + 10 * sr - offset]

            # Process an extra second at both ends to avoid vocoder edge artifacts.
            changed = librosa.effects.pitch_shift(
                b[start - shift - sr : start - shift + 11 * sr], sr=sr, n_steps=pitch
            )[sr:-sr]
            docs = extract(
                [cut(v, 0), cut(b, 0), cut(b, shift), changed], sr, None, None
            )
            if not docs:
                continue
            a, *partners = map(_frames, docs)
            if not all(render(heads[0], a, c) for c in partners):
                continue
            result = []
            for h in heads:
                outcomes = []
                for j, c in enumerate(partners):
                    s, ms, curve = finish(h, a, c, render(h, a, c))
                    mae = np.mean(
                        abs(ms + np.array(curve[:4]) + (lag * 1000 if j else 0))
                    )
                    ok = (s + (pitch if j == 2 else 0)) % 12 == 0
                    time = mae <= 232 if j else not any(curve) and ms == 0
                    outcomes.append([ok, time, ok and time, mae])
                result.append(outcomes)
            rows.append(result)
            print(i + 1, flush=True)
    x = np.array(rows)
    print(
        "unpad",
        json.dumps(
            dict(
                available=available,
                n=len(rows),
                counts=x[:, :, :, :3].sum(0).astype(int).tolist(),
                mae=x[:, :, :, 3].mean(0).round(2).tolist(),
                reduction=[summary(x[:, 0, j, 3] - x[:, 1, j, 3]) for j in range(3)],
            )
        ),
    )


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:4]), int(sys.argv[4]) if len(sys.argv) > 4 else 8)
