"""Musician-facing pulse diagnostics. No change to the DAW beat grid."""
import numpy as np
import pytest

from tools.audio_features import rhythm_evidence


@pytest.mark.parametrize("notes", [2, 3, 4])
def test_repeating_accent_resolves_subdivision_only_with_evidence(notes):
    fps = 120
    times = np.arange(0, 10, .75 / notes)
    beats = times[::notes]
    strength = np.zeros(10 * fps)
    strength[np.rint(times * fps).astype(int)] = 1
    assert rhythm_evidence(80, times, beats, strength, fps)["confidence"] == "ambiguous"
    strength[np.rint(beats * fps).astype(int)] = 5
    result = rhythm_evidence(80, times, beats, strength, fps)
    assert result["confidence"] == "medium"
    assert result["pulse_bpm"] == 80 * notes
    assert result["subdivision"] == notes
    # A single loud entrance cannot establish the meter.
    strength[1:] = np.minimum(strength[1:], 1)
    assert rhythm_evidence(80, times, beats, strength, fps)["confidence"] == "ambiguous"


def test_gradual_rubato_does_not_get_a_fixed_grid():
    times = np.cumsum(np.linspace(.32, .78, 24))
    result = rhythm_evidence(110, times, times)
    assert result["confidence"] == "low"
    assert result["reason"] == "timing_varies"


def test_steady_subdivisions_in_both_halves_can_support_sparse_syllables():
    fps = 48
    e = np.zeros(16 * fps)
    e[::12] = 1
    e[::24] = 4
    beats = np.arange(0, 16, .5)
    onsets = beats[[1, 4, 5, 8, 11, 13, 17, 20, 22, 24, 25, 28, 30]]
    value = rhythm_evidence(120, onsets, beats, e, fps)
    assert value["confidence"] == "medium" and value["reason"] == "steady_subdivisions"
    e[len(e)//2:] = 0
    assert rhythm_evidence(120, onsets, beats, e, fps)["confidence"] == "low"
