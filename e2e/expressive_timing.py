"""Offline diagnostic. Render new note timing from existing piano attacks in memory."""
import librosa
import numpy as np
from real_music import _measure, examples


def render(y, gaps):
    # Retain real attack timbre and pitch. Do not stretch the original file.
    sr = 22050
    onsets = librosa.onset.onset_detect(y=y, sr=sr, units="samples")
    notes = [y[max(0, i-512):i+sr//3] for i in onsets if len(y)-i >= sr//3]
    if len(notes) < 4:
        raise ValueError("Need several piano attacks")
    starts = (np.cumsum(gaps) * sr).astype(int)
    audio = np.zeros(starts[-1] + sr, dtype=np.float32)
    for i, start in enumerate(starts):
        note = notes[i % len(notes)]
        taper = np.minimum(1, np.arange(len(note))/150) * np.linspace(1, 0, len(note))**2
        audio[start:start+len(note)] += note * taper
    return audio


def main():
    for family, item, y, sr, _ in examples(None, {"nylon": [1374, 1375], "piano": [25489, 270724]}):
        samples = librosa.resample(y, orig_sr=sr, target_sr=22050)
        if family == "nylon":
            print(family, item, _measure(samples, 22050)["rhythm"])
            continue
        for label, gaps in [("steady", np.full(28, .5)), ("slowing", np.linspace(.32, .82, 28)),
                            ("accelerating", np.linspace(.82, .32, 28))]:
            result = _measure(render(samples, gaps), 22050)
            print(family, item, label, result["rhythm"])
            if label == "steady":
                assert abs(result["bpm"] - 120) < 5
            else:
                assert result["bpm"] is None and result["rhythm"].get("reason") == "timing_varies"


if __name__ == "__main__":
    main()
