"""Read official test stems only. A separate drum passage supplies the tempo proxy."""

import sys
import json
import zipfile
from pathlib import Path

import numpy as np
from part_data import read, artist, windows, frames, encode_frames
import librosa
import soxr


def reference(x, sr):
    audio = soxr.resample(x, sr, 22050)
    if np.std(audio) < 0.002:
        return
    envelope = librosa.onset.onset_strength(y=audio, sr=22050, hop_length=128)
    if len(envelope) < 200 or envelope.max() < 0.01:
        return
    lag = int(np.argmax(librosa.autocorrelate(envelope)[55:161]) + 55)
    return 60 * 22050 / (128 * lag)


def run(archive, out):
    result = []
    with zipfile.ZipFile(archive) as z:
        for i, path in enumerate(
            sorted(
                p
                for p in z.namelist()
                if p.startswith("test/") and p.endswith("/vocals.wav")
            )
        ):
            vocal, sr = read(z, path)
            drums, other = read(z, path.replace("vocals.wav", "drums.wav"))
            assert sr == other
            start = next(windows(vocal, sr, 1), None)
            if start is None:
                continue
            # Three non-overlapping regions. Query and candidate never share a song.
            pos = start + 20 if (start + 40) * sr <= len(drums) else start - 20
            if pos < 0:
                continue
            t = [
                reference(drums[(pos + k) * sr : (pos + k + 10) * sr], sr)
                for k in (0, 10)
            ]
            if not all(t) or abs(
                np.log2(t[0] / t[1]) - round(np.log2(t[0] / t[1]))
            ) > np.log2(1.03):
                continue
            for k, kind, y in [(start, "vocal", vocal), (start + 10, "drums", drums)]:
                record = encode_frames(frames(y[k * sr : (k + 10) * sr], sr))
                if record["n_frames"]:
                    result.append(
                        dict(
                            id=i,
                            kind=kind,
                            user=artist(path),
                            key=None,
                            tempo=t[0],
                            record=record,
                        )
                    )
            print(i, len(result), flush=True)
    out.write_text(json.dumps(result))


if __name__ == "__main__":
    run(sys.argv[1], Path(sys.argv[2]))
