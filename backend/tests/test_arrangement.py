"""Counterexamples for the offline arrangement experiment."""

import numpy as np

from ranking.beat_sync import Frames


def clip(notes, chords=False, length=36):
    pitches = np.repeat(notes, length)
    n = len(pitches)
    chroma = np.eye(12)[pitches % 12].T
    if chords:
        chroma += 0.72 * np.roll(chroma, 4, axis=0) + 0.63 * np.roll(chroma, 7, axis=0)
    return Frames(
        chroma,
        (np.arange(n) % length == 0).astype(float),
        np.ones(n),
        np.arange(n) * 512 / 22050,
        n * 512 / 22050,
    )


LINE = np.array([0, 4, 7, 5, 0, 9, 11, 4, 2, 0])


def test_response_tracks_contour_even_if_speed_and_key_differ():
    from ranking.arrangement import compare

    a, b = clip(LINE), clip(LINE + 2, length=31)
    evidence = compare(a, b)
    assert evidence["motif_steps"] >= 6
    assert evidence == compare(b, a)
    assert compare(a, clip(LINE[::-1]))["motif_steps"] < 5


def test_layer_features_require_local_alignment_not_just_matching_chroma():
    from ranking.arrangement import design

    a, b, c = clip(LINE), clip(LINE, True), clip(np.roll(LINE, 3), True)
    assert design(a, b)[0] > design(a, c)[0]
    np.testing.assert_allclose(design(a, b), design(b, a), atol=1e-6)


def test_same_melody_is_not_a_backing_track():
    from ranking.arrangement import compare, decide

    cue = compare(clip(LINE), clip(LINE + 2))
    choice = decide("voice", "lead", [cue, cue], [2.0, 2.0])
    assert choice["mode"] == "answer" and not choice["group"]
    assert decide("voice", "mix", [cue, cue], [2.0, 2.0])["mode"] == "separate"
    assert decide("voice", "voice", [cue, cue], [2.0, 2.0])["mode"] == "answer"


def test_stable_pair_needs_multiple_independent_windows_and_complementary_parts():
    from ranking.arrangement import decide

    cue = {"motif_steps": 0, "support": 2.5, "overlap": 0.75}
    assert decide("voice", "bed", [cue, cue], [2.0, 1.0]) == dict(mode="layer", group=True)
    assert not decide("voice", "bed", [cue], [2.0])["group"]
    assert not decide("voice", "bed", [cue, {**cue, "support": -5}], [2.0, 1.0])["group"]
    assert not decide("voice", "lead", [cue, cue], [2.0, 1.0])["group"]
    assert decide("voice", "unknown", [cue, cue], [2.0, 1.0])["mode"] == "separate"
    assert decide("voice", "bed", [], [])["mode"] == "separate"


def test_missing_evidence_never_fabricates_a_match():
    from ranking.arrangement import compare, decide

    assert compare(None, clip(LINE)) is None
    assert compare(clip([0] * 10), clip([0] * 10))["motif_steps"] == 0
    assert decide("voice", "bed", [None, None], [4.0, 3.0])["mode"] == "separate"


def test_duplicate_is_not_an_answer_or_an_extra_project():
    from ranking.arrangement import compare, decide

    cue = compare(clip(LINE), clip(LINE))
    assert decide("voice", "voice", [cue, cue], [4, 4])["mode"] == "separate"


def test_a_short_common_turn_is_not_an_answer_by_itself():
    from ranking.arrangement import decide

    cue = {"motif_steps": 4, "support": -1, "overlap": 0.8}
    assert decide("voice", "voice", [cue, cue], [-1.0, -2.0])["mode"] == "separate"


def test_drafts_require_unique_partners_and_do_not_chain_or_steal():
    from ranking.arrangement import draft_pairs

    rows = [
        dict(a=1, b=2, mode="layer", group=True),
        dict(a=2, b=3, mode="layer", group=True),
        dict(a=4, b=5, mode="answer", group=True),
        dict(a=5, b=6, mode="separate", group=False),
    ]
    assert draft_pairs(rows) == [rows[2]]
    assert draft_pairs(rows, assigned={4}) == []


def test_memory_and_producer_receive_a_nonbinding_preview():
    from agents.memory import _compute_pairwise_signals
    from ranking.beat_sync import encode_frames

    def doc(x):
        return dict(
            type="audio",
            detected_part="lead_vocal",
            representations=dict(beat_frames=encode_frames(clip(x))),
        )

    evidence = _compute_pairwise_signals(doc(LINE), doc(LINE + 2))["arrangement"]
    assert evidence["mode"] == "answer" and not evidence.get("group")
    assert "chroma" not in evidence
    assert "arrangement" not in _compute_pairwise_signals(doc(LINE), {"type": "text"})


def test_mix_order_is_explicit_and_backward_compatible():
    import pytest
    from pydantic import ValidationError

    from api.routes.projects import MixSettings

    values = dict(left="a" * 24, right="b" * 24, offset_ms=0, loop=False, balance=50, revision=0)
    assert MixSettings(**values).arrangement == "layer"
    assert (
        MixSettings(**values, arrangement="answer").model_dump(exclude_unset=True)["arrangement"]
        == "answer"
    )
    with pytest.raises(ValidationError):
        MixSettings(**values, arrangement="move_project")
