"""Known notes, ambiguous tonality, and deliberately wrong model answers."""

import numpy as np
import pytest

from tools.music_evidence import constrain, listen, tonal_estimate

RATE = 22050


def notes(midi, sr=RATE, speed=0.5):
    t = np.arange(round(sr * speed)) / sr
    return np.concatenate(
        [
            0.35 * np.sin(2 * np.pi * 440 * 2 ** ((pitch - 69) / 12) * t) * np.exp(-3 * t)
            for pitch in midi
        ]
    ).astype("float32")


@pytest.mark.parametrize("rate", [16000, 22050, 44100, 48000])
def test_open_fifth_has_signed_intervals_but_no_major_or_minor(rate):
    facts = listen(notes([57, 64, 69, 64] * 2, rate), rate)
    assert facts["intervals"] == [7, 5, -5, -7, 7, 5, -5]
    assert facts["repetition"] and facts["pitch_classes"] == ["E", "A"]
    assert facts["contour"] == "mixed"
    assert facts["key_supported"] is False


@pytest.mark.parametrize("distance", [-12, -7, -1, 1, 3, 4, 5, 6, 7, 12])
def test_steps(distance):
    evidence = listen(notes([60, 60 + distance]), RATE)
    assert evidence["intervals"] == [distance]
    assert not evidence["repetition"]


def test_reject_noise_chords_and_silence():
    rng = np.random.default_rng(17)
    for y in [np.zeros(RATE), rng.standard_normal(RATE), notes([60, 62]) + notes([67, 69])]:
        facts = listen(y, RATE)
        assert not facts["intervals"] and not facts["repetition"]
        assert not facts["pitch_classes"]


@pytest.mark.parametrize("root", range(12))
@pytest.mark.parametrize("mode", ["major", "minor"])
def test_tonal_support_and_transposition(root, mode):
    profile = np.zeros(12)
    profile[[0, 4 if mode == "major" else 3, 7, 2, 5]] = [1, 0.7, 0.8, 0.35, 0.35]
    names = "C C# D D# E F F# G G# A A# B".split()
    assert tonal_estimate(np.roll(profile, root)) == (names[root], mode)


def test_key_abstains():
    for chroma in (np.zeros(12), np.ones(12), np.eye(12)[0] + np.eye(12)[7]):
        assert tonal_estimate(chroma) == (None, None)


def test_false_claims_cannot_reach_embedding():
    facts = listen(notes([57, 64, 69, 64] * 2), RATE)
    raw = {
        "title": "Descending C minor hook",
        "key": "C",
        "tags": [
            "staccato synth",
            "dissonant minor second",
            "descending three-note motif",
            "小二度",
        ],
        "structure_hint": "near_complete_demo",
        "suggestion": "Emphasise the minor second.",
    }
    result = constrain(raw, facts)
    assert result["tags"] == ["staccato synth"]
    assert result["structure_hint"] == "melodic_motif"
    assert result.get("key") is None and "minor" not in result.get("suggestion", "")
    assert result["title"] and "Descending" not in result["title"]
    assert raw["key"] == "C"


def test_structure_is_a_hint_and_user_words_are_not_rewritten():
    facts = listen(notes([60, 64, 67]), RATE)
    result = constrain({"structure_hint": "chorus_candidate", "transcript": "In C minor"}, facts)
    assert result["transcript"] == "In C minor"
    assert result["structure_hint"] is None
    assert (
        constrain({"structure_hint": "hook_candidate"}, facts)["structure_hint"] == "melodic_motif"
    )
    assert (
        constrain({"structure_hint": "lyric_fragment", "transcript": "Hey"}, facts)[
            "structure_hint"
        ]
        == "lyric_fragment"
    )
    assert (
        constrain({"structure_hint": "verse_candidate"}, listen(np.zeros(RATE), RATE))[
            "structure_hint"
        ]
        is None
    )


@pytest.mark.parametrize(
    "mode,scale",
    [
        ("major", [0, 2, 4, 5, 7, 9, 11, 12]),
        ("minor", [0, 2, 3, 5, 7, 8, 10, 12]),
    ],
)
@pytest.mark.parametrize("root,name", [(48, "C"), (50, "D"), (53, "F"), (57, "A")])
def test_known_scales_from_pcm(mode, scale, root, name):
    import librosa

    wave = notes([root + p for p in scale])
    cqt = librosa.feature.chroma_cqt(y=wave, sr=RATE)
    assert tonal_estimate(cqt) == (name, mode)
    assert listen(wave, RATE)["intervals"] == np.diff(scale).tolist()


def test_gaps_do_not_create_steps_and_short_repetition_does_not_prove_a_chorus():
    phrase = notes([60, 62, 67])
    facts = listen(np.concatenate([phrase, np.zeros(RATE), phrase]), RATE)
    assert facts["intervals"] == [2, 5]
    assert facts["repetition"] and facts["phrase_count"] == 2
    assert (
        constrain({"structure_hint": "hook_candidate"}, facts)["structure_hint"] == "hook_candidate"
    )
    assert (
        constrain({"structure_hint": "chorus_candidate"}, facts)["structure_hint"]
        == "melodic_motif"
    )


def test_long_continuous_tone_cannot_establish_a_section_even_with_words():
    facts = listen(notes([60], speed=18), RATE)
    result = constrain({"transcript": "oo", "structure_hint": "chorus_candidate"}, facts)
    assert result["structure_hint"] is None


def test_unrelated_tone_groups_do_not_become_a_direction_for_the_entire_clip():
    facts = listen(np.concatenate([notes([60, 63]), np.zeros(RATE), notes([69, 65])]), RATE)
    assert facts["contour"] == "mixed"
    assert not facts["repetition"]
