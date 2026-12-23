"""Offline diagnostic for the notes and keys of controlled, monophonic input."""

import io
import sys
from collections import Counter
from pathlib import Path

import librosa
import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from tools.audio_features import _measure  # noqa: E402
from tools.music_evidence import listen, tonal_estimate  # noqa: E402

NAMES = "C C# D D# E F F# G G# A A# B".split()
RATE = 22050


def phrase(root, notes, rng):
    # Non-integer tuning, two overtones, varied note lengths and quiet noise.
    sounds = []
    for step in notes:
        t = np.arange(int(RATE * rng.uniform(.31, .55))) / RATE
        hz = 440 * 2 ** ((root + step - 69 + rng.uniform(-.12, .12)) / 12)
        phase = t * 2 * np.pi * hz
        carrier = np.sin(phase) + .28 * np.sin(2 * phase) + .17 * np.sin(3 * phase)
        env = np.minimum(1, 90 * t) * np.exp(-3 * t)
        sounds.append(.4 * env * carrier + .001 * rng.standard_normal(len(t)))
    return np.concatenate(sounds).astype("float32")


def check_capture():
    """Reproduce the cold and warm upload, including WAV quantization."""
    frequencies = [220, 261.626, 330, 220, 293.665, 246.942, 330, 220]
    t = np.arange(RATE // 2) / RATE
    env = np.exp(-4 * t) * np.minimum(80 * t, 1)
    y = np.concatenate([
        (.18 * np.sin(2 * np.pi * f * t) + .035 * np.sin(4 * np.pi * f * t)) * env
        for f in frequencies
    ])
    with io.BytesIO() as wav:
        sf.write(wav, y, RATE, format="WAV", subtype="PCM_16")
        wav.seek(0)
        samples, sr = sf.read(wav, dtype="float32")
    measured = _measure(samples, sr)
    facts = listen(samples, sr)
    assert facts["intervals"] == [3, 4, -7, 5, -3, 5, -7]
    assert (measured["estimated_key"], measured["estimated_mode"]) == ("A", "minor")
    assert measured["bpm"] is None
    assert measured["rhythm"]["confidence"] == "ambiguous"
    assert abs(measured["rhythm"]["pulse_bpm"] - 120) < 2
    print("capture WAV", {
        "attacks_per_minute": 60 * sr / len(t),
        "rhythm": measured["rhythm"],
        "published_bpm": measured["bpm"],
        "steps": facts["intervals"],
        "key": measured["estimated_key"],
        "mode": measured["estimated_mode"],
    })


def check_clicks():
    # Click rate is known. Half/double-time interpretations should remain
    # unresolved when they conflict with the observed pulse.
    counts = Counter()
    for rate in [60, 75, 90, 100, 110, 120, 140, 150, 160, 180]:
        y = librosa.clicks(times=np.arange(0, 9, 60 / rate), sr=RATE)
        measured = _measure(y, RATE)
        rhythm = measured["rhythm"]
        assert abs(rhythm["pulse_bpm"] - rate) / rate < .03
        if measured["bpm"] is not None:
            assert abs(measured["bpm"] - rate) / rate < .05
        counts[rhythm["confidence"]] += 1
        print("clicks", rate, rhythm, "published", measured["bpm"])
    print("click confidence", dict(counts))


def check_no_pulse_and_swing():
    t = np.arange(10 * RATE) / RATE
    swing = np.sort(np.r_[np.arange(0, 10, .5), np.arange(1 / 3, 10, .5)])
    for name, waveform in (
        ("silence", np.zeros_like(t)),
        ("noise", np.random.default_rng(19).standard_normal(len(t)) * .2),
        ("drone", .15 * np.sin(2 * np.pi * 220 * t)),
        ("swing", librosa.clicks(times=swing, sr=RATE)),
    ):
        measured = _measure(waveform.astype("float32"), RATE)
        print(name, measured["rhythm"])
        if name == "swing":
            assert measured["rhythm"]["confidence"] == "medium"
            assert abs(measured["bpm"] - 120) < 5
        else:
            assert measured["bpm"] is None


def run():
    rng = np.random.default_rng(801)
    for kind, notes in [
        ("major", [0, 4, 7, 12, 5, 2, 7, 0]),
        ("minor", [0, 3, 7, 12, 5, 2, 7, 0]),
        ("open fifth", [0, 7, 12, 7] * 2),
    ]:
        counts = Counter()
        for root in range(48, 60):
            y = phrase(root, notes, rng)
            facts = listen(y, RATE)
            key = tonal_estimate(librosa.feature.chroma_cqt(y=y, sr=RATE))
            if facts["key_supported"] is False:
                key = (None, None)
            if facts["intervals"] == np.diff(notes).tolist():
                counts["all_steps_match"] += 1
            if facts["repetition"]:
                counts["repeat"] += 1
            if key == (None, None):
                counts["abstain"] += 1
            elif key == (NAMES[root % 12], kind):
                counts["correct_key"] += 1
            else:
                counts["wrong_key"] += 1
        print(kind, "n=12", dict(counts))
        assert counts["all_steps_match"] == 12
        if kind == "open fifth":
            assert counts["repeat"] == counts["abstain"] == 12
        else:
            assert counts["correct_key"] == 12
    check_capture()
    check_clicks()
    check_no_pulse_and_swing()


if __name__ == "__main__":
    run()
