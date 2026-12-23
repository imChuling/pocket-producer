from dataclasses import replace

import numpy as np
import pytest
from test_melody_fit import phrase


def test_clock_requires_consensus_beyond_pickup():
    from ranking.phrase_fit import action

    evidence = np.zeros((4, 101))
    assert action(evidence, 1) == ("abstain", 0)
    evidence[0, 18] = 20
    evidence[1:, 50] = 4
    assert action(evidence, 1) == ("keep", 0)
    evidence[1:, 77] = 9
    assert action(evidence, 1) == ("adjust", 27)
    evidence[1:, 50] = 0
    evidence[2:, 77] = 0
    evidence[2:, 32] = 20
    assert action(evidence, 1) == ("abstain", 0)


def test_clock_has_no_wrap_or_first_attack_anchor():
    from ranking.phrase_fit import match

    x = np.random.default_rng(25).normal(size=(431, 8))
    y = np.pad(x[:-19], ((19, 0), (0, 0)))
    peaks = match(x, y).argmax(1)
    assert list(peaks) == [31] * 4
    with pytest.raises(ValueError):
        from ranking.phrase_fit import Clock

        Clock(dict(cost=float("nan")))


def test_bass_is_optional_and_validated():
    from ranking.beat_sync import decode_frames, encode_frames

    c = phrase()
    assert decode_frames(encode_frames(c)).bass is None
    c = replace(c, bass=np.ones_like(c.chroma))
    data = encode_frames(c)
    np.testing.assert_allclose(decode_frames(data).bass, c.bass)
    data["bass"] = "bad"
    assert decode_frames(data).bass is None


def test_dominant_resolution_and_inversion_require_bass():
    from ranking.functional import analyze

    rolls = [[0, 4, 7], [2, 5, 9, 0], [7, 11, 2, 5], [0, 4, 7]]
    notes = np.repeat([np.isin(np.arange(12), chord) for chord in rolls], 8, axis=0)
    assert analyze(notes)["inversion"] is None
    for shift in range(12):
        bass = np.eye(12)[np.repeat([0, 2, 11, 0], 8)]
        r = analyze(np.roll(notes, shift, axis=1), np.roll(bass, shift, axis=1))
        assert r["tonic"] == shift and r["mode"] == "major"
        assert r["function"][19] == "V7"
        assert r["inversion"][19] == 1
        assert r["inversion"][26] == 0


def test_locked_clock_ignores_an_unrelated_transposition_and_rejects_flat_evidence():
    from types import SimpleNamespace

    from ranking.phrase_fit import locked

    clock = SimpleNamespace(cost=0.05)
    raw = np.zeros((4, 101))
    logits = np.zeros((11, 12))
    logits[0, 8] = 100
    assert locked(clock, raw, logits, 0.3) == ("abstain", 0)
    logits[8, 5] = 12
    assert locked(clock, raw, logits, 0.3) == ("adjust", 697)
    logits[8, 5] = 0
    logits[5, 5] = 12
    assert locked(clock, raw, logits, 0.3) == ("keep", 0)


def test_unclear_bass_and_silent_chords_do_not_invent_a_cadence():
    from ranking.functional import analyze

    result = analyze(np.zeros((16, 12)), np.zeros((16, 12)))
    assert result["tonic"] is None and result["mode"] is None
    assert all(v is None for v in result["function"] + result["inversion"])
    np.testing.assert_allclose(result["posterior"].sum((1, 2)), 1)


def test_r24_capture_persists_low_register_only_on_opt_in(monkeypatch):
    from types import SimpleNamespace

    from ranking import ingest, sketch_match
    from ranking.beat_sync import SAMPLE_RATE, decode_frames

    t = np.arange(2 * SAMPLE_RATE) / SAMPLE_RATE
    song = np.sin(2 * np.pi * 110 * t) * 0.1
    node = object()
    for field in reversed(("library", "harmonic", "melody", "guard", "joint", "clock")):
        node = SimpleNamespace(**{field: node})
    monkeypatch.setattr(sketch_match, "load_model", lambda _: node)
    monkeypatch.delenv("POCKET_SKETCH_WEIGHTS", raising=False)
    before = ingest.beat_frames_record(song, SAMPLE_RATE)
    monkeypatch.setenv("POCKET_SKETCH_WEIGHTS", "phrase")
    after = ingest.beat_frames_record(song, SAMPLE_RATE)
    assert np.mean(decode_frames(after).bass[9]) > 0.9
    after.pop("bass")
    assert before == after


def test_relative_mode_can_abstain_without_changing_the_scale():
    from ranking.functional import relative_mode

    key = np.ones(24)
    assert relative_mode(key, 0) is None
    key[21] = 8
    assert relative_mode(key, 0) == (9, "minor")
    key[21] = 0.1
    assert relative_mode(key, 0) == (0, "major")
