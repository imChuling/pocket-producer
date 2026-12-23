"""Build a new private test window per song, with a proxy monophonic hum."""

import json
import sys
import hashlib
import zipfile
from pathlib import Path
import numpy as np
from part_data import partition, read, windows, extract, SAMPLE_RATE


def hum(y):
    import librosa
    from scipy.ndimage import median_filter

    f0 = librosa.yin(y, fmin=75, fmax=720, sr=SAMPLE_RATE, hop_length=256)
    level = librosa.feature.rms(y=y, frame_length=1024, hop_length=256)[0]
    t = np.arange(len(y)) / 256
    pitch = np.interp(t, np.arange(len(f0)), median_filter(f0, 5))
    phase = 2 * np.pi * np.cumsum(pitch) / SAMPLE_RATE
    amp = np.interp(
        t, np.arange(len(level)), np.where(level > 0.08 * level.max(), level, 0)
    )
    return (
        (np.sin(phase) + 0.24 * np.sin(2 * phase) + 0.09 * np.sin(3 * phase)) * amp
    ).astype("float32")


def build(archive, dest, window=2, second=False):
    import soxr

    dest.mkdir(exist_ok=True)
    with zipfile.ZipFile(archive) as z:
        for i, path in enumerate(partition(z.namelist())["test"]):
            out = dest / (hashlib.sha256(path.encode()).hexdigest() + ".json")
            if out.exists():
                continue
            voice, sr = read(z, path)
            choices = list(windows(voice, sr, window))
            if len(choices) != window:
                continue
            start = choices[-1]
            mix, s = read(z, path.replace("vocals.wav", "mixture.wav"))
            assert sr == s and all(abs(t - start) >= 20 for t in choices[:-1])
            if second:
                start += 10
            section = slice(start * sr, (start + 10) * sr)
            v = soxr.resample(voice[section], sr, SAMPLE_RATE)
            b = soxr.resample(mix[section] - voice[section], sr, SAMPLE_RATE)
            docs = extract([v, b, hum(v)], SAMPLE_RATE, None, None)
            if docs:
                out.write_text(json.dumps(docs))
            print(i + 1, flush=True)


if __name__ == "__main__":
    build(
        *map(Path, sys.argv[1:3]),
        int(sys.argv[3]) if len(sys.argv) > 3 else 2,
        "--second" in sys.argv,
    )
