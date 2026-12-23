"""Offline timing diagnostic on four ASAP/MAESTRO concerts. See round-twelve.md."""
import argparse
import sys
from collections import defaultdict
from pathlib import Path

import librosa
import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

PIECES = (
    "Chopin_Etudes_op_10_12_HuNY03M", "Rachmaninoff_Preludes_op_23_6_Nikiforov14M",
    "Beethoven_Piano_Sonatas_3-2_MiyashitaM04M", "Bach_Prelude_bwv_863_TongB01M",
)


def score_attacks(path):
    """Extract simultaneous score notes from these two .match file versions."""
    text = path.read_text()
    if "info(midiClockRate,500000)" not in text or "info(midiClockUnits,480)" not in text:
        raise ValueError("Unexpected MIDI timing")
    notes = defaultdict(list)
    for row in text.splitlines():
        if not row.startswith("snote(") or ")-note(" not in row:
            continue
        left, right = row.split(")-note(")
        beat = float(left.split("],", 1)[1].split(",")[4])
        # Quarter-note locations in this very slow Adagio are ~2.6 s apart.
        if path.name.startswith("Beethoven_"):
            beat *= 4
        if beat.is_integer():
            # Version 5 writes pitch as [letter,accidental],octave.
            tick = int(right.split("],")[1].split(",")[1] if "[" in right else right.split(",")[2])
            notes[int(beat)].append(tick / 960)
    return {b: np.median(values) for b, values in notes.items()}


def windows(folder):
    for item in PIECES:
        notes = score_attacks(folder / (item + ".match"))
        y, sr = sf.read(folder / (item + ".mp3"), dtype="float32", always_2d=True)
        for start in range(0, len(y)//sr - 11, 12):
            gaps = [notes[b+1]-t for b, t in notes.items()
                    if start <= t and b+1 in notes and t < notes[b+1] <= start+12]
            if len(gaps) < 8:
                continue
            low, high = np.percentile(gaps, [10, 90])
            spread = high/low
            label = "variable" if spread >= 1.4 else "steady" if spread <= 1.20 else "middle"
            audio = y[start*sr:(start+12)*sr].mean(axis=1)
            yield item.split("_")[0], start, label, spread, librosa.resample(
                audio, orig_sr=sr, target_sr=22050,
            )


def run(folder):
    from tools.audio_features import rhythm_evidence

    for piece, start, label, spread, audio in windows(folder):
        sr = 22050
        tempo, frames = librosa.beat.beat_track(y=audio, sr=sr)
        env = librosa.onset.onset_strength(y=audio, sr=sr)
        times = librosa.onset.onset_detect(onset_envelope=env, sr=sr, units="time")
        beats = librosa.frames_to_time(frames, sr=sr)
        result = rhythm_evidence(float(np.mean(tempo)), times, beats, env, sr / 512)
        print(piece, start, label, round(float(spread), 2), result["confidence"],
              result.get("reason", "-"), result["tracker_bpm"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    run(parser.parse_args().folder)
