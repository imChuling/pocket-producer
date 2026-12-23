"""Compare aligned training vocals and backing tracks locally without exporting audio."""
import argparse
import io
import sys
import zipfile
from pathlib import Path

import librosa
import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))


def pairs(path, count=16):
    with zipfile.ZipFile(path) as archive:
        names = sorted(n for n in archive.namelist() if "train/" in n and n.endswith("/vocals.wav"))
        if len(names) < count:
            raise ValueError("Not enough training songs")
        for name in names[:count]:
            voice, sr = sf.read(io.BytesIO(archive.read(name)), dtype="float32", always_2d=True)
            vocal = voice.mean(axis=1)
            del voice
            energy = (vocal[:len(vocal)//sr*sr].reshape(-1, sr)**2).mean(axis=1)
            start = np.convolve(energy, np.ones(20), "valid").argmax() * sr
            segment = slice(start, start + 20*sr)
            mix_path = name.replace("vocals.wav", "mixture.wav")
            mixture, rate = sf.read(
                io.BytesIO(archive.read(mix_path)), dtype="float32", always_2d=True,
            )
            assert rate == sr
            backing = mixture[segment].mean(axis=1) - vocal[segment]
            del mixture
            yield [librosa.resample(audio, orig_sr=sr, target_sr=22050)
                   for audio in (vocal[segment], backing)]


def summarize(records):
    from tools.part_evidence import voice_and_backing

    hits = misses = missing = mismatched = unavailable = 0
    phrase = [0, 0]
    repeated = [0, 0]
    supported = [0, 0]
    for i, (vocals, _) in enumerate(records):
        for j, (_, backing) in enumerate(records):
            cue = voice_and_backing(vocals, backing)
            evidence = cue["coordinated_changes"]
            if cue != voice_and_backing(backing, vocals):
                raise AssertionError("Order-dependent evidence")
            varied = bool(cue.get("shared_rhythm_seconds"))
            aligned = bool(cue.get("repeated_alignment"))
            phrase[int(i != j)] += varied
            repeated[int(i != j)] += aligned
            supported[int(i != j)] += varied or aligned
            if i == j:
                hits += evidence is True
                misses += evidence is False
                missing += evidence is None
            else:
                mismatched += evidence is True
                unavailable += evidence is None
    return {"same_song_support": hits, "same_song_no_support": misses, "same_song_unknown": missing,
            "different_song_support": mismatched, "different_song_unknown": unavailable,
            "different_song_pairs": len(records)*(len(records)-1),
            "phrase_same": phrase[0], "phrase_different": phrase[1],
            "repeated_same": repeated[0], "repeated_different": repeated[1],
            "theme_cue_same": supported[0], "theme_cue_different": supported[1]}


def as_pair(frames):
    from ranking.beat_sync import encode_frames

    return [
        {"type": "audio", "tags": [tag], "representations": {"beat_frames": encode_frames(clip)}}
        for tag, clip in zip(["lead vocal", "backing track"], frames)
    ]


if __name__ == "__main__":
    from ranking.beat_sync import frames

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--blocks", type=int, default=2, choices=range(1, 7),
                        help="Number of disjoint blocks of 16 training songs")
    args = parser.parse_args()
    count = args.blocks * 16
    records = [as_pair([frames(y, 22050) for y in pair]) for pair in pairs(args.archive, count)]
    for start in range(0, count, 16):
        print(start, summarize(records[start:start+16]))
